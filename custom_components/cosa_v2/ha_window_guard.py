"""Passive Home Assistant T110 driver for the Cosa V2 guard.

No device writes are possible here: the manager and gateway are hard-disabled.
Production control requires a separate verified transport cutover.
"""
from __future__ import annotations

import asyncio
from datetime import timedelta
import logging
import time

from homeassistant.core import callback
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_interval
from homeassistant.helpers.storage import Store

from .control_gateway import CosaControlGateway
from .control_manager import CosaControlManager

_LOGGER = logging.getLogger(__name__)
WINDOW_DEBOUNCE_SECONDS = 5.0


class PassiveWindowGuard:
    def __init__(self, hass, entry):
        self.hass = hass
        self.entry = entry
        self.window_entity = getattr(entry, "options", {}).get("window_entity")
        if not isinstance(self.window_entity, str) or not self.window_entity.startswith("binary_sensor."):
            raise ValueError("A binary sensor must be explicitly configured")
        self.store = Store(hass, 1, f"cosa_v2_window_guard_{entry.entry_id}")
        self.manager = None
        self._unsubscribe = []
        self._tasks = set()

    def _schedule(self, coro):
        async def run_and_publish():
            before = dict(self.manager.status)
            await coro
            if self.manager.status != before:
                self.hass.bus.async_fire(
                    "cosa_v2_guard_updated", {"entry_id": self.entry.entry_id}
                )
        task = self.hass.async_create_task(run_and_publish())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def async_start(self):
        from .control_transport import CosaVendorTransport

        # The vendor adapter is ready for attended verification, but three
        # independent gates are still FALSE: API client, gateway and manager.
        # No config option or dashboard interaction can turn them on.
        transport = CosaVendorTransport(self.entry.runtime_data.client, self.entry.data["device_id"])
        gateway = CosaControlGateway(sender=transport.send, reader=transport.read)
        self.manager = CosaControlManager(
            endpoint_id=self.entry.data["device_id"],
            gateway=gateway,
            persist=self.store.async_save,
            enabled=False,
            debounce=WINDOW_DEBOUNCE_SECONDS,
            initial_mode="off",
            initial_setpoint=None,
        )
        saved = await self.store.async_load()
        if isinstance(saved, dict):
            await self.manager.restore(saved)

        @callback
        def on_contact(event):
            state = event.data.get("new_state")
            value = state.state if state is not None else "unknown"
            if value not in ("on", "off"):
                value = "unknown"
            self._schedule(self.manager.observe_window(value, time.monotonic()))

        @callback
        def on_tick(now):
            self._schedule(self.manager.tick(time.monotonic()))

        self._unsubscribe.append(async_track_state_change_event(self.hass, [self.window_entity], on_contact))
        self._unsubscribe.append(async_track_time_interval(self.hass, on_tick, timedelta(seconds=1)))
        # Observe the current value only for diagnostics; restore() does not
        # treat a single closed reading as approval to resume.
        state = self.hass.states.get(self.window_entity)
        self._schedule(self.manager.observe_window(state.state if state else "unknown", time.monotonic()))
        _LOGGER.info("Cosa V2 passive window guard attached (writes disabled)")

    async def async_stop(self):
        for unsubscribe in self._unsubscribe:
            unsubscribe()
        self._unsubscribe.clear()
        for task in tuple(self._tasks):
            task.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
