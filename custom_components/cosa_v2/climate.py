"""Read-only climate view of validated Cosa V2 state."""
from __future__ import annotations

import time

from homeassistant.components.climate import ClimateEntity, ClimateEntityFeature, HVACMode
from homeassistant.const import UnitOfTemperature


class CosaV2Climate(ClimateEntity):
    """Display supported state only; no thermostat control methods."""

    _attr_has_entity_name = True
    _attr_name = "Thermostat (read-only)"
    _attr_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_precision = 0.1
    _attr_supported_features = ClimateEntityFeature(0)
    _attr_hvac_modes = [HVACMode.HEAT, HVACMode.AUTO, HVACMode.OFF]
    _attr_should_poll = False

    def __init__(self, coordinator, device_name: str, update_coordinator=None) -> None:
        self._coordinator = coordinator
        self._device_name = device_name
        self._update_coordinator = update_coordinator
        self._attr_unique_id = f"cosa_v2_{coordinator.endpoint_id}_climate"

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if self._update_coordinator is not None:
            self.async_on_remove(self._update_coordinator.async_add_listener(self.async_write_ha_state))
        self._attr_device_name = self._device_name

    @property
    def available(self) -> bool:
        return self._coordinator.is_fresh(time.monotonic())

    @property
    def current_temperature(self) -> float | None:
        data = self._coordinator.data
        return data.room_temperature if data and self.available else None

    @property
    def target_temperature(self) -> float | None:
        data = self._coordinator.data
        return data.target_temperature if data and self.available else None

    @property
    def hvac_mode(self) -> HVACMode | None:
        data = self._coordinator.data
        if not data or not self.available:
            return None
        if data.option == "frozen" or data.mode == "off":
            return HVACMode.OFF
        if data.mode in ("auto", "automatic", "schedule"):
            return HVACMode.AUTO
        if data.mode == "manual":
            return HVACMode.HEAT
        return None

    @property
    def extra_state_attributes(self) -> dict:
        data = self._coordinator.data
        if not data or not self.available:
            return {}
        return {"cosa_mode": data.mode, "cosa_option": data.option, "combi_state": data.combi_state}


async def async_setup_entry(hass, entry, async_add_entities):
    runtime = entry.runtime_data
    async_add_entities([CosaV2Climate(runtime.coordinator, entry.data.get("device_name") or "Cosa", runtime.update_coordinator)])
