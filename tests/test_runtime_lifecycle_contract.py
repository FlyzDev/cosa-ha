"""Catch accidental self-unload during Cosa V2 initial setup.

Behavior regression: first setup must leave its platforms alive and arm
the passive window monitor; only an explicit unload may clean them up.
"""
import asyncio
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace

from custom_components import cosa_v2


def test_preview_service_has_home_assistant_metadata():
    services = Path(cosa_v2.__file__).with_name("services.yaml")
    assert services.exists()
    text = services.read_text(encoding="utf-8")
    assert "set_desired_preview:" in text
    assert "temperature:" in text
    assert "mode:" in text
    assert '- "off"' in text  # YAML 1.1 otherwise treats off as boolean False.


def test_guard_sensor_events_use_home_assistant_async_callback():
    sensor_source = Path(cosa_v2.__file__).with_name("sensor.py").read_text(encoding="utf-8")
    assert "from homeassistant.core import callback" in sensor_source
    assert "        @callback\n        def on_update(event):" in sensor_source


def test_setup_does_not_unload_itself_and_starts_passive_monitor(monkeypatch):
    calls = {"forward": 0, "unload": 0, "start": 0, "stop": 0, "coordinator_shutdown": 0, "updates_shutdown": 0}

    class FakeCosaCoordinator:
        def __init__(self, hass, client, endpoint_id):
            self.data = None
            self.endpoint_id = endpoint_id

        async def async_refresh_snapshot(self):
            return SimpleNamespace(device_id=self.endpoint_id)

        async def async_shutdown(self):
            calls["coordinator_shutdown"] += 1

    class FakeUpdates:
        def __init__(self, hass, logger, *, name, update_method, update_interval):
            self.update_method = update_method

        async def async_config_entry_first_refresh(self):
            await self.update_method()

        async def async_shutdown(self):
            calls["updates_shutdown"] += 1

    class FakeGuard:
        def __init__(self, hass, entry):
            self.entry = entry
            self.manager = SimpleNamespace(status={"control_enabled": False})

        async def async_start(self):
            calls["start"] += 1

        async def async_stop(self):
            calls["stop"] += 1

    async def forward(*args):
        calls["forward"] += 1

    async def unload(*args):
        calls["unload"] += 1
        return True

    exception_mod = ModuleType("homeassistant.exceptions")
    exception_mod.ConfigEntryAuthFailed = type("ConfigEntryAuthFailed", (Exception,), {})
    exception_mod.ConfigEntryNotReady = type("ConfigEntryNotReady", (Exception,), {})
    homeassistant_mod = ModuleType("homeassistant")
    homeassistant_mod.__path__ = []
    guard_mod = ModuleType("custom_components.cosa_v2.ha_window_guard")
    guard_mod.PassiveWindowGuard = FakeGuard
    monkeypatch.setitem(sys.modules, "homeassistant", homeassistant_mod)
    monkeypatch.setitem(sys.modules, "homeassistant.exceptions", exception_mod)
    monkeypatch.setitem(sys.modules, "custom_components.cosa_v2.ha_window_guard", guard_mod)
    monkeypatch.setattr(cosa_v2, "CosaApiClient", lambda **kwargs: object())
    monkeypatch.setattr(cosa_v2, "CosaCoordinator", FakeCosaCoordinator)
    monkeypatch.setattr(cosa_v2, "DataUpdateCoordinator", FakeUpdates)
    monkeypatch.setattr(cosa_v2, "async_get_clientsession", lambda hass: object())

    class FakeServices:
        def __init__(self):
            self.handlers = {}

        def has_service(self, domain, service):
            return (domain, service) in self.handlers

        def async_register(self, domain, service, handler):
            self.handlers[(domain, service)] = handler

        def async_remove(self, domain, service):
            self.handlers.pop((domain, service), None)

    services = FakeServices()
    events = []
    bus = SimpleNamespace(async_fire=lambda event_type, data: events.append((event_type, data)))
    hass = SimpleNamespace(
        data={}, services=services, bus=bus,
        config_entries=SimpleNamespace(
            async_forward_entry_setups=forward, async_unload_platforms=unload
        ),
    )
    entry = SimpleNamespace(
        entry_id="fake-entry", data={"auth_token": "unit-only", "device_id": "unit-device"},
        options={"window_entity": "binary_sensor.synthetic_contact"}, runtime_data=None
    )

    assert asyncio.run(cosa_v2.async_setup_entry(hass, entry)) is True
    assert calls["forward"] == 1
    assert calls["unload"] == 0
    assert calls["start"] == 1
    assert entry.runtime_data.passive_guard is not None
    assert ("cosa_v2", "set_desired_preview") in services.handlers
    assert ("cosa_v2_guard_updated", {"entry_id": "fake-entry"}) in events
    assert calls["coordinator_shutdown"] == 0

    assert asyncio.run(cosa_v2.async_unload_entry(hass, entry)) is True
    assert calls["unload"] == 1
    assert calls["stop"] == 1
    assert calls["coordinator_shutdown"] == 1
    assert calls["updates_shutdown"] == 1
    assert not services.handlers
