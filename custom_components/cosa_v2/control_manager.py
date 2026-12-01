"""HA-independent serialized Cosa V2 control policy.

This layer does not register services or subscribe to Home Assistant by itself.
It requires a verified transport and a durable HA-backed persist callback.
"""
from __future__ import annotations

import asyncio
from typing import Awaitable, Callable

from .window_guard import GuardEffect, WindowGuard


class CosaControlManager:
    def __init__(
        self,
        *,
        endpoint_id: str,
        gateway,
        persist: Callable[[dict], Awaitable[None]],
        enabled: bool = False,
        initial_mode: str = "off",
        initial_setpoint: float | None = None,
        debounce: float = 5.0,
    ) -> None:
        self._endpoint_id = endpoint_id
        self._gateway = gateway
        self._persist = persist
        self._enabled = enabled
        self._guard = WindowGuard(mode=initial_mode, setpoint=initial_setpoint, debounce=debounce)
        self._lock = asyncio.Lock()
        self.last_error: str | None = None
        self.last_confirmed_mode: str | None = None

    @property
    def status(self) -> dict:
        result = self._guard.snapshot()
        result.update({
            "sensor": self._guard.sensor,
            "control_enabled": self._enabled,
            "last_error": self.last_error,
            "last_confirmed_mode": self.last_confirmed_mode,
        })
        return result

    async def restore(self, snapshot: dict) -> None:
        async with self._lock:
            self._guard.restore(snapshot)
            await self._persist(self._guard.snapshot())

    async def observe_window(self, state: str, observed_at: float) -> None:
        async with self._lock:
            before = self._guard.snapshot()
            effects = self._guard.on_window_state(state, observed_at)
            after = self._guard.snapshot()
            if after != before:
                await self._persist(after)
            await self._apply(effects)

    async def tick(self, now: float) -> None:
        async with self._lock:
            before = self._guard.snapshot()
            effects = self._guard.on_tick(now)
            after = self._guard.snapshot()
            if after != before:
                await self._persist(after)
            await self._apply(effects)

    async def request(self, mode: str, setpoint: float | None) -> dict:
        async with self._lock:
            effects = self._guard.set_desired(mode, setpoint)
            # Durable desired state before any physical side effect.
            await self._persist(self._guard.snapshot())
            await self._apply(effects)
            return self.status

    async def _apply(self, effects: list[GuardEffect]) -> None:
        if not self._enabled:
            return
        for effect in effects:
            # An unconfirmed safety-Off permanently blocks automatic heating resume
            # until a separate explicit reconciliation/owner action clears the fault.
            if self.last_error is not None and effect.mode != "off":
                continue
            # Never apply a stale generation from a previous desired selection.
            if effect.generation != self._guard.generation:
                continue
            receipt = await self._gateway.apply(
                self._endpoint_id,
                desired_mode=effect.mode,
                desired_setpoint=effect.setpoint if effect.mode == "manual" else None,
            )
            if receipt.accepted:
                self.last_confirmed_mode = effect.mode
                self.last_error = None
            else:
                self.last_error = receipt.error or "command_unconfirmed"