"""Configuration entry lifecycle tests in an installed Home Assistant runtime."""
import asyncio
from types import SimpleNamespace

import pytest

pytest.importorskip("homeassistant")

from homeassistant.exceptions import ConfigEntryAuthFailed


class FakeCoordinator:
    created = []
    def __init__(self, hass, client, endpoint_id):
        self.endpoint_id = endpoint_id
        self.data = None
        self.closed = False
        self.created.append(self)

    async def async_refresh_snapshot(self):
        return SimpleNamespace(device_id=self.endpoint_id)

    async def async_shutdown(self):
        self.closed = True


def setup_mocks(monkeypatch, *, error=None):
    from custom_components import cosa_v2
    class Client:
        def __init__(self, session, base_url, token):
            self.token = token

    class Coordinator(FakeCoordinator):
        async def async_refresh_snapshot(self):
            if error:
                raise error
            return await super().async_refresh_snapshot()

    class FakeUpdateCoordinator:
        def __init__(self, hass, logger, *, name, update_method, update_interval):
            self.update_method = update_method
            self.update_interval = update_interval
            self.closed = False

        async def async_config_entry_first_refresh(self):
            from homeassistant.exceptions import ConfigEntryNotReady
            from homeassistant.helpers.update_coordinator import UpdateFailed
            try:
                await self.update_method()
            except UpdateFailed as exc:
                raise ConfigEntryNotReady("first update unavailable") from exc

        async def async_shutdown(self):
            self.closed = True

    FakeCoordinator.created.clear()
    monkeypatch.setattr(cosa_v2, "CosaApiClient", Client)
    monkeypatch.setattr(cosa_v2, "CosaCoordinator", Coordinator)
    monkeypatch.setattr(cosa_v2, "DataUpdateCoordinator", FakeUpdateCoordinator)
    monkeypatch.setattr(cosa_v2, "async_get_clientsession", lambda hass: object())
    manager = SimpleNamespace(
        async_forward_entry_setups=async_func(None),
        async_unload_platforms=async_func(True),
    )
    hass = SimpleNamespace(config_entries=manager)
    entry = SimpleNamespace(
        data={"device_id": "sample-1", "auth_token": "fake-token"},
        runtime_data=None,
    )
    return cosa_v2, hass, entry


def async_func(result):
    async def caller(*args, **kwargs):
        return result
    return caller


def test_setup_and_unload_release_coordinator(monkeypatch):
    integration, hass, entry = setup_mocks(monkeypatch)
    assert asyncio.run(integration.async_setup_entry(hass, entry)) is True
    assert entry.runtime_data.coordinator.endpoint_id == "sample-1"
    assert asyncio.run(integration.async_unload_entry(hass, entry)) is True
    assert FakeCoordinator.created[-1].closed is True


def test_verified_auth_error_triggers_reauth(monkeypatch):
    from custom_components.cosa_v2.api import CosaAuthError
    integration, hass, entry = setup_mocks(monkeypatch, error=CosaAuthError("expired"))
    with pytest.raises(ConfigEntryAuthFailed):
        asyncio.run(integration.async_setup_entry(hass, entry))


def test_transient_error_does_not_trigger_reauth(monkeypatch):
    from custom_components.cosa_v2.api import CosaTransientError
    from homeassistant.exceptions import ConfigEntryNotReady
    integration, hass, entry = setup_mocks(monkeypatch, error=CosaTransientError("timeout"))
    with pytest.raises(ConfigEntryNotReady):
        asyncio.run(integration.async_setup_entry(hass, entry))

def test_setup_arms_periodic_ha_reconciliation(monkeypatch):
    integration, hass, entry = setup_mocks(monkeypatch)
    observed = []

    class FakeUpdateCoordinator:
        def __init__(self, hass, logger, *, name, update_method, update_interval):
            observed.append(("interval", update_interval.total_seconds()))
            self.update_method = update_method

        async def async_config_entry_first_refresh(self):
            await self.update_method()

        async def async_shutdown(self):
            observed.append(("shutdown", True))

    monkeypatch.setattr(integration, "DataUpdateCoordinator", FakeUpdateCoordinator, raising=False)
    assert asyncio.run(integration.async_setup_entry(hass, entry)) is True
    assert observed[0] == ("interval", 30)
    assert entry.runtime_data.update_coordinator is not None
    assert asyncio.run(integration.async_unload_entry(hass, entry)) is True
    assert ("shutdown", True) in observed
