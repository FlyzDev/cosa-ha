"""Home Assistant service adapter with a fake HA bus; no vendor calls."""
import asyncio
from types import SimpleNamespace

from custom_components.cosa_v2.ha_preview import register_preview_service, unregister_preview_service
from custom_components.cosa_v2.control_manager import CosaControlManager


class FakeServices:
    def __init__(self):
        self.handlers = {}
    def has_service(self, domain, service):
        return (domain, service) in self.handlers
    def async_register(self, domain, service, handler):
        self.handlers[(domain, service)] = handler
    def async_remove(self, domain, service):
        self.handlers.pop((domain, service), None)


def test_preview_service_registered_once_and_saves_without_vendor_write():
    async def scenario():
        hass = SimpleNamespace(data={}, services=FakeServices(), bus=SimpleNamespace(async_fire=lambda *a, **k: None))
        records = []
        async def save(snapshot):
            records.append(dict(snapshot))
        class ImpossibleGateway:
            async def apply(self, *args, **kwargs):
                raise AssertionError("physical write forbidden")
        manager = CosaControlManager(endpoint_id="fixture", gateway=ImpossibleGateway(), persist=save, enabled=False)
        register_preview_service(hass, "entry1", manager)
        assert list(hass.services.handlers) == [("cosa_v2", "set_desired_preview")]
        handler = hass.services.handlers[("cosa_v2", "set_desired_preview")]
        await handler(SimpleNamespace(data={"mode": "schedule", "temperature": 19.5}))
        assert records[-1]["desired_mode"] == "schedule"
        assert records[-1]["desired_setpoint"] == 19.5
        register_preview_service(hass, "entry1", manager)
        assert len(hass.services.handlers) == 1
        unregister_preview_service(hass, "entry1")
        assert not hass.services.handlers
    asyncio.run(scenario())


def test_multi_entry_preview_requires_target():
    async def scenario():
        hass = SimpleNamespace(data={}, services=FakeServices(), bus=SimpleNamespace(async_fire=lambda *a, **k: None))
        async def save(snapshot): pass
        class ImpossibleGateway:
            async def apply(self, *args, **kwargs):
                raise AssertionError("device write")
        for entry in ("e1", "e2"):
            register_preview_service(hass, entry, CosaControlManager(endpoint_id=entry, gateway=ImpossibleGateway(), persist=save))
        handler = hass.services.handlers[("cosa_v2", "set_desired_preview")]
        import pytest
        with pytest.raises(ValueError, match="entry_id"):
            await handler(SimpleNamespace(data={"mode": "manual", "temperature": 20}))
        unregister_preview_service(hass, "e1")
        assert hass.services.handlers
        unregister_preview_service(hass, "e2")
        assert not hass.services.handlers
    asyncio.run(scenario())
