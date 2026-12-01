"""Diagnostic sensors for validated Cosa V2 snapshots."""
from __future__ import annotations

import time
from datetime import datetime, timezone

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.core import callback
from homeassistant.const import EntityCategory, UnitOfTemperature, UnitOfTime, PERCENTAGE


class CosaV2FreshnessSensor(SensorEntity):
    """Expose last-verified snapshot age even after climate expires."""

    _attr_has_entity_name = True
    _attr_name = "Last good update age"
    _attr_native_unit_of_measurement = UnitOfTime.SECONDS
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_should_poll = False

    def __init__(self, coordinator, device_name: str, update_coordinator=None) -> None:
        self._coordinator = coordinator
        self._update_coordinator = update_coordinator
        self._attr_device_name = device_name
        self._attr_unique_id = f"cosa_v2_{coordinator.endpoint_id}_last_good_age"

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if self._update_coordinator is not None:
            self.async_on_remove(self._update_coordinator.async_add_listener(self.async_write_ha_state))

    @property
    def available(self) -> bool:
        return self._coordinator.last_success is not None

    @property
    def native_value(self) -> int | None:
        if self._coordinator.last_success is None:
            return None
        return max(0, int(time.monotonic() - self._coordinator.last_success))

    @property
    def extra_state_attributes(self) -> dict:
        recorded_at = getattr(self._coordinator, "last_success_wallclock", None)
        return {
            "last_success_utc": datetime.fromtimestamp(recorded_at, tz=timezone.utc).isoformat()
        } if recorded_at is not None else {}


class CosaV2MeasurementSensor(SensorEntity):
    """A read-only scalar measurement from a fresh, validated snapshot."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_state_class = SensorStateClass.MEASUREMENT

    _MEASUREMENTS = {
        "room_temperature": ("Room temperature", SensorDeviceClass.TEMPERATURE, UnitOfTemperature.CELSIUS),
        "target_temperature": ("Target temperature", SensorDeviceClass.TEMPERATURE, UnitOfTemperature.CELSIUS),
        "humidity": ("Humidity", SensorDeviceClass.HUMIDITY, PERCENTAGE),
    }

    def __init__(self, coordinator, field: str, update_coordinator=None) -> None:
        if field not in self._MEASUREMENTS:
            raise ValueError("Unsupported measurement")
        self._coordinator = coordinator
        self._field = field
        self._update_coordinator = update_coordinator
        self._attr_name, self._attr_device_class, self._attr_native_unit_of_measurement = self._MEASUREMENTS[field]
        self._attr_unique_id = f"cosa_v2_{coordinator.endpoint_id}_{field}"

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if self._update_coordinator is not None:
            self.async_on_remove(self._update_coordinator.async_add_listener(self.async_write_ha_state))

    @property
    def available(self) -> bool:
        return self._coordinator.is_fresh(time.monotonic())

    @property
    def native_value(self) -> float | None:
        data = self._coordinator.data
        return getattr(data, self._field) if data is not None and self.available else None


class CosaV2WindowProtectionSensor(SensorEntity):
    """Desired window-guard intent, including changes made while the window is open."""

    _attr_has_entity_name = True
    _attr_name = "Window protection"
    _attr_suggested_object_id = "cosa_v2_window_protection"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_should_poll = False

    def __init__(self, runtime, entry_id: str, endpoint_id: str) -> None:
        self._runtime = runtime
        self._entry_id = entry_id
        self._attr_unique_id = f"cosa_v2_{endpoint_id}_window_protection"

    def _status(self) -> dict:
        guard = self._runtime.passive_guard
        return guard.manager.status if guard is not None and guard.manager is not None else {}

    @property
    def native_value(self) -> str:
        return self._status().get("phase", "unavailable")

    @property
    def extra_state_attributes(self) -> dict:
        state = self._status()
        return {
            "desired_mode": state.get("desired_mode"),
            "desired_setpoint": state.get("desired_setpoint"),
            "window_sensor": state.get("sensor", "unknown"),
            "control_enabled": state.get("control_enabled", False),
            "last_error": state.get("last_error"),
            "last_confirmed_mode": state.get("last_confirmed_mode"),
        }

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        @callback
        def on_update(event):
            if event.data.get("entry_id") in (None, self._entry_id):
                self.async_write_ha_state()
        for event_type in ("cosa_v2_guard_updated", "cosa_v2_preview_updated"):
            self.async_on_remove(self.hass.bus.async_listen(event_type, on_update))


async def async_setup_entry(hass, entry, async_add_entities):
    runtime = entry.runtime_data
    name = entry.data.get("device_name") or "Cosa"
    async_add_entities([
        CosaV2FreshnessSensor(runtime.coordinator, name, runtime.update_coordinator),
        *(CosaV2MeasurementSensor(runtime.coordinator, field, runtime.update_coordinator)
          for field in ("room_temperature", "target_temperature", "humidity")),
        *([CosaV2WindowProtectionSensor(runtime, entry.entry_id, runtime.coordinator.endpoint_id)]
          if getattr(entry, 'options', {}).get('window_entity') else []),
    ])
