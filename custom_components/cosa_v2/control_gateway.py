"""Serialized command confirmation barrier for Cosa V2.

Disabled by default. The transport callbacks must be independently verified
against the current vendor contract before any live integration supplies them.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from math import isfinite
from typing import Awaitable, Callable


@dataclass(frozen=True)
class ConfirmedControlResult:
    accepted: bool
    confirmed_mode: str | None = None
    confirmed_setpoint: float | None = None
    error: str | None = None


class CosaControlGateway:
    """Validate, send once, inspect semantic ACK, then confirm fresh state."""

    def __init__(
        self,
        *,
        sender: Callable[[str, float | None], Awaitable[dict]],
        reader: Callable[[], Awaitable[tuple[str, float | None]]],
        enabled: bool = False,
        verified_modes: set[str] | frozenset[str] = frozenset(),
        minimum: float = 5.0,
        maximum: float = 35.0,
    ) -> None:
        self._sender = sender
        self._reader = reader
        self._enabled = enabled
        self._verified_modes = frozenset(verified_modes)
        self._minimum = minimum
        self._maximum = maximum
        self._locks: dict[str, asyncio.Lock] = {}

    async def apply(
        self, endpoint_id: str, *, desired_mode: str, desired_setpoint: float | None
    ) -> ConfirmedControlResult:
        if not self._enabled:
            return ConfirmedControlResult(False, error="read_only_gate")
        if not endpoint_id or desired_mode not in self._verified_modes:
            return ConfirmedControlResult(False, error="unverified_mode")
        if desired_setpoint is not None and (
            isinstance(desired_setpoint, bool)
            or not isinstance(desired_setpoint, (float, int))
            or not isfinite(desired_setpoint)
            or not self._minimum <= desired_setpoint <= self._maximum
        ):
            return ConfirmedControlResult(False, error="invalid_setpoint")
        if desired_mode == "off" and desired_setpoint is not None:
            return ConfirmedControlResult(False, error="invalid_off_setpoint")

        lock = self._locks.setdefault(endpoint_id, asyncio.Lock())
        async with lock:
            try:
                acknowledgement = await self._sender(desired_mode, desired_setpoint)
            except Exception:
                # Outcome may be uncertain, do not resend.
                return ConfirmedControlResult(False, error="uncertain_outcome")
            if not isinstance(acknowledgement, dict) or acknowledgement.get("ok") != 1:
                return ConfirmedControlResult(False, error="vendor_rejected")
            try:
                mode, setpoint = await self._reader()
            except Exception:
                return ConfirmedControlResult(False, error="snapshot_unavailable")
            mode_matches = mode == desired_mode
            temperature_matches = desired_setpoint is None or (
                setpoint is not None
                and isfinite(setpoint)
                and abs(setpoint - desired_setpoint) <= 0.11
            )
            if not mode_matches or not temperature_matches:
                return ConfirmedControlResult(False, mode, setpoint, "snapshot_mismatch")
            return ConfirmedControlResult(True, mode, setpoint)
