"""Staged Cosa vendor adapter, wired behind three disabled control gates.

Contract based on observed legacy source; actual writes remain gated until
an attended physical test validates current server ACK/readback semantics.
"""
from __future__ import annotations

from math import isfinite

from .window_guard import SUPPORTED_MODES


class CosaVendorTransport:
    def __init__(self, client, endpoint_id: str):
        if not endpoint_id:
            raise ValueError("An endpoint is required")
        self.client = client
        self.endpoint_id = endpoint_id

    async def send(self, mode: str, setpoint: float | None) -> dict:
        if mode not in SUPPORTED_MODES:
            raise ValueError("Unsupported mode")
        if mode == "manual":
            if (
                not isinstance(setpoint, (int, float))
                or isinstance(setpoint, bool)
                or not isfinite(setpoint)
                or not 5 <= setpoint <= 35
            ):
                raise ValueError("Manual setpoint required between 5 and 35 degrees")
            # Resolve and validate the complete profile before the first write.
            targets = await self.client.async_control_temperatures(self.endpoint_id)
            targets["home"] = float(setpoint)
            await self.client.async_control_command(self.endpoint_id, mode="manual")
            await self.client.async_control_command(self.endpoint_id, option="home")
            return await self.client.async_control_command(
                self.endpoint_id, target_temperatures=targets
            )
        if setpoint is not None:
            # Cosa Auto Control/Weekly Schedule targets are governed by the
            # user's preset/schedule; changing a target here would select Manual.
            raise ValueError("Setpoint is only supported in manual mode")
        if mode == "off":
            return await self.client.async_control_command(self.endpoint_id, option="frozen")
        return await self.client.async_control_command(self.endpoint_id, mode=mode)

    async def read(self) -> tuple[str | None, float | None]:
        snapshot = await self.client.async_get_endpoint(self.endpoint_id)
        if snapshot.option == "frozen":
            return ("off", None)
        if snapshot.mode == "manual":
            return ("manual", snapshot.target_temperature)
        if snapshot.mode in ("auto", "schedule"):
            return (snapshot.mode, None)
        return (None, None)
