"""Read-only Cosa V2 entity behavior against the installed Home Assistant runtime."""
import time
from types import SimpleNamespace

import pytest

pytest.importorskip("homeassistant")

from custom_components.cosa_v2.models import EndpointSnapshot


def snapshot(*, received_at, device_id="sample-1"):
    return EndpointSnapshot(
        device_id=device_id,
        room_temperature=21.4,
        target_temperature=22.0,
        humidity=43.0,
        mode="manual",
        option="home",
        combi_state="on",
        received_at=received_at,
    )


class DummyCoordinator:
    endpoint_id = "sample-1"
    data = None
    stale_after_seconds = 120
    last_success = None
    consecutive_failures = 0
    last_error = None

    def is_fresh(self, now):
        return self.data is not None and now - self.data.received_at < 120


def test_platforms_bind_read_only_entities_to_ha_refresh_coordinator():
    import asyncio
    from custom_components.cosa_v2 import climate, sensor
    pure = DummyCoordinator()
    updates = object()
    entry = SimpleNamespace(entry_id="test-entry", data={"device_name": "Salon"}, runtime_data=SimpleNamespace(coordinator=pure, update_coordinator=updates))
    climate_added = []
    sensor_added = []
    asyncio.run(climate.async_setup_entry(None, entry, climate_added.extend))
    asyncio.run(sensor.async_setup_entry(None, entry, sensor_added.extend))
    assert climate_added[0]._update_coordinator is updates
    assert sensor_added[0]._update_coordinator is updates


def test_climate_initially_unavailable_and_read_only():
    from custom_components.cosa_v2.climate import CosaV2Climate
    coordinator = DummyCoordinator()
    entity = CosaV2Climate(coordinator, "Salon")
    assert entity.available is False
    assert entity._attr_unique_id == "cosa_v2_sample-1_climate"
    from homeassistant.components.climate import ClimateEntityFeature
    assert entity.supported_features == ClimateEntityFeature(0)
    from homeassistant.const import UnitOfTemperature
    entity.hass = SimpleNamespace(config=SimpleNamespace(units=SimpleNamespace(temperature_unit=UnitOfTemperature.CELSIUS)))
    assert entity.capability_attributes is not None
    assert not hasattr(entity, "async_set_temperature") or entity.async_set_temperature.__func__.__qualname__.startswith("ClimateEntity.")


def test_climate_maps_valid_current_read_only_snapshot():
    from custom_components.cosa_v2.climate import CosaV2Climate
    coordinator = DummyCoordinator()
    coordinator.data = snapshot(received_at=time.monotonic())
    entity = CosaV2Climate(coordinator, "Salon")
    assert entity.available is True
    assert entity.current_temperature == 21.4
    assert entity.target_temperature == 22.0


def test_climate_becomes_unavailable_after_stale_deadline():
    from custom_components.cosa_v2.climate import CosaV2Climate
    coordinator = DummyCoordinator()
    coordinator.data = snapshot(received_at=time.monotonic() - 121)
    entity = CosaV2Climate(coordinator, "Salon")
    assert entity.available is False


def test_read_only_measurement_sensors_publish_fresh_snapshots_and_expire():
    from custom_components.cosa_v2.sensor import CosaV2MeasurementSensor
    coordinator = DummyCoordinator()
    coordinator.data = snapshot(received_at=time.monotonic())
    for field, expected in (("room_temperature", 21.4), ("target_temperature", 22.0), ("humidity", 43.0)):
        entity = CosaV2MeasurementSensor(coordinator, field)
        assert entity.unique_id == f"cosa_v2_sample-1_{field}"
        assert entity.available is True
        assert entity.native_value == expected
    coordinator.data = snapshot(received_at=time.monotonic() - 121)
    entity = CosaV2MeasurementSensor(coordinator, "room_temperature")
    assert entity.available is False
    assert entity.native_value is None


def test_sensor_diagnostic_values_and_stable_identity():
    from custom_components.cosa_v2.sensor import CosaV2FreshnessSensor
    coordinator = DummyCoordinator()
    coordinator.data = snapshot(received_at=time.monotonic() - 5)
    coordinator.last_success = coordinator.data.received_at
    entity = CosaV2FreshnessSensor(coordinator, "Salon")
    assert entity.unique_id == "cosa_v2_sample-1_last_good_age"
    assert 0 <= entity.native_value < 10
    assert entity.available is True
    coordinator.data = snapshot(received_at=time.monotonic() - 130)
    coordinator.last_success = coordinator.data.received_at
    assert entity.available is True
    assert entity.native_value >= 120


def test_freshness_sensor_exposes_last_success_timestamp_for_recorder_canary():
    from custom_components.cosa_v2.sensor import CosaV2FreshnessSensor
    coordinator = DummyCoordinator()
    coordinator.last_success_wallclock = 1_600_000_000.0
    coordinator.last_success = time.monotonic()
    entity = CosaV2FreshnessSensor(coordinator, "Salon")
    assert entity.extra_state_attributes == {"last_success_utc": "2020-09-13T12:26:40+00:00"}
