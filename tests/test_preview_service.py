"""Safe desired-only preview registry. No HA services or physical Cosa writes."""
import asyncio

import pytest

from custom_components.cosa_v2.preview_service import PreviewServiceRegistry
from custom_components.cosa_v2.control_manager import CosaControlManager


class ImpossibleGateway:
    calls = 0

    async def apply(self, *args, **kwargs):
        self.calls += 1
        raise AssertionError("preview must never write to heater")


def test_preview_persists_newest_selection_while_window_open_with_no_device_write():
    async def scenario():
        saved = []
        async def persist(snapshot):
            saved.append(dict(snapshot))
        gateway = ImpossibleGateway()
        manager = CosaControlManager(
            endpoint_id="fixture", gateway=gateway, persist=persist,
            enabled=False, initial_mode="manual", initial_setpoint=22,
        )
        registry = PreviewServiceRegistry()
        registry.register("entry1", manager)
        await manager.observe_window("on", 0)
        await manager.tick(30)
        result = await registry.request(mode="schedule", temperature=19.5)
        assert result["desired_mode"] == "schedule"
        assert result["phase"] == "protected"
        assert saved[-1]["desired_setpoint"] == 19.5
        assert gateway.calls == 0
        await manager.observe_window("off", 31)
        await manager.tick(61)
        assert manager.status["desired_mode"] == "schedule"
        assert gateway.calls == 0
    asyncio.run(scenario())


def test_preview_rejects_ambiguous_target_and_invalid_modes():
    async def scenario():
        async def persist(snapshot): pass
        registry = PreviewServiceRegistry()
        a = CosaControlManager(endpoint_id="a", gateway=ImpossibleGateway(), persist=persist)
        b = CosaControlManager(endpoint_id="b", gateway=ImpossibleGateway(), persist=persist)
        registry.register("entry1", a)
        registry.register("entry2", b)
        with pytest.raises(ValueError, match="entry_id"):
            await registry.request(mode="manual", temperature=21)
        with pytest.raises(ValueError, match="mode"):
            await registry.request(entry_id="entry1", mode="invented", temperature=21)
        with pytest.raises(ValueError, match="off"):
            await registry.request(entry_id="entry1", mode="off", temperature=21)
        with pytest.raises(ValueError, match="entry"):
            await registry.request(entry_id="missing", mode="manual", temperature=21)
    asyncio.run(scenario())


def test_preview_rejects_live_enabled_manager_even_for_valid_mode():
    async def scenario():
        async def persist(snapshot): pass
        registry = PreviewServiceRegistry()
        manager = CosaControlManager(endpoint_id="a", gateway=ImpossibleGateway(), persist=persist, enabled=True)
        registry.register("entry1", manager)
        with pytest.raises(RuntimeError, match="disabled"):
            await registry.request(mode="manual", temperature=23)
    asyncio.run(scenario())
