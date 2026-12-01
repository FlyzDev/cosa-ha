"""Explicit desired-only preview boundary for Cosa V2.

Safe while read-only canary is active. This registry NEVER upgrades a manager
to writable; it refuses any manager that is physically enabled.
"""
from __future__ import annotations

from math import isfinite

from .window_guard import SUPPORTED_MODES


class PreviewServiceRegistry:
    def __init__(self) -> None:
        self._managers: dict[str, object] = {}

    def register(self, entry_id: str, manager: object) -> None:
        if not entry_id or manager is None:
            raise ValueError("entry_id and manager required")
        self._managers[entry_id] = manager

    def unregister(self, entry_id: str) -> None:
        self._managers.pop(entry_id, None)

    @property
    def count(self) -> int:
        return len(self._managers)

    async def request(
        self, *, mode: str, temperature: float | None, entry_id: str | None = None
    ) -> dict:
        if entry_id is None:
            if len(self._managers) != 1:
                raise ValueError("entry_id required when none/multiple Cosa devices exist")
            entry_id = next(iter(self._managers))
        manager = self._managers.get(entry_id)
        if manager is None:
            raise ValueError("Unknown entry_id")
        if manager.status["control_enabled"]:
            raise RuntimeError("preview disabled for writable controller")
        if mode not in SUPPORTED_MODES:
            raise ValueError("Unsupported mode")
        if mode == "off" and temperature is not None:
            raise ValueError("off mode requires no temperature")
        if temperature is not None and (
            isinstance(temperature, bool)
            or not isinstance(temperature, (int, float))
            or not isfinite(temperature)
            or not 5 <= temperature <= 35
        ):
            raise ValueError("Invalid preview temperature")
        return await manager.request(mode, temperature)
