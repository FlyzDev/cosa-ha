"""Vendor adapter never writes unless explicitly gated by its API client."""
import asyncio
import pytest

from custom_components.cosa_v2.control_transport import CosaVendorTransport
from custom_components.cosa_v2.api import CosaRejectedError


class FakeClient:
    def __init__(self):
        self.calls = []
        self.mode = "manual"
        self.option = "home"
        self.targets = {"home": 21, "away": 16, "sleep": 18, "custom": 22}
        self.rejected = None

    async def async_control_temperatures(self, endpoint_id):
        self.calls.append(("read_presets", endpoint_id))
        return dict(self.targets)

    async def async_control_command(self, endpoint_id, *, mode=None, option=None, target_temperatures=None):
        name = "setMode" if mode else "setOption" if option else "setTargetTemperatures"
        self.calls.append((name, mode or option or target_temperatures))
        if self.rejected == name:
            raise CosaRejectedError("fixture rejected")
        if mode:
            self.mode = mode
            if self.option == "frozen":
                self.option = "home"
        if option:
            self.option = option
        if target_temperatures:
            self.targets = dict(target_temperatures)
        return {"ok": 1}

    async def async_get_endpoint(self, endpoint_id):
        from types import SimpleNamespace
        self.calls.append(("fresh_read", endpoint_id))
        return SimpleNamespace(mode=self.mode, option=self.option,
                               target_temperature=self.targets.get(self.option))


def test_off_is_vendor_frozen_option_and_readback_maps_off():
    async def scenario():
        client = FakeClient()
        transport = CosaVendorTransport(client, "unit")
        assert await transport.send("off", None) == {"ok": 1}
        assert client.calls == [("setOption", "frozen")]
        assert await transport.read() == ("off", None)
    asyncio.run(scenario())


def test_auto_and_schedule_use_distinct_vendor_modes():
    async def scenario():
        client = FakeClient()
        transport = CosaVendorTransport(client, "unit")
        await transport.send("auto", None)
        await transport.send("schedule", None)
        assert client.calls == [("setMode", "auto"), ("setMode", "schedule")]
        assert (await transport.read())[0] == "schedule"
    asyncio.run(scenario())


def test_manual_validates_then_preserves_unselected_preset_temperatures():
    async def scenario():
        client = FakeClient()
        transport = CosaVendorTransport(client, "unit")
        await transport.send("manual", 19.5)
        assert client.calls == [
            ("read_presets", "unit"),
            ("setMode", "manual"),
            ("setOption", "home"),
            ("setTargetTemperatures", {"home": 19.5, "away": 16, "sleep": 18, "custom": 22}),
        ]
        assert await transport.read() == ("manual", 19.5)
    asyncio.run(scenario())


def test_missing_or_invalid_manual_setpoint_causes_zero_writes():
    async def scenario():
        client = FakeClient()
        transport = CosaVendorTransport(client, "unit")
        with pytest.raises(ValueError):
            await transport.send("manual", None)
        with pytest.raises(ValueError):
            await transport.send("manual", 100)
        assert client.calls == []
    asyncio.run(scenario())


def test_rejected_vendor_intermediate_ack_stops_without_followup():
    async def scenario():
        client = FakeClient()
        client.rejected = "setMode"
        transport = CosaVendorTransport(client, "unit")
        with pytest.raises(CosaRejectedError):
            await transport.send("manual", 20)
        assert client.calls == [("read_presets", "unit"), ("setMode", "manual")]
    asyncio.run(scenario())


def test_transport_rejects_setpoint_on_schedule_and_auto_to_prevent_manual_override():
    async def scenario():
        client = FakeClient()
        transport = CosaVendorTransport(client, "unit")
        with pytest.raises(ValueError):
            await transport.send("schedule", 18)
        with pytest.raises(ValueError):
            await transport.send("auto", 21)
        assert client.calls == []
    asyncio.run(scenario())


def test_transport_and_gateway_confirm_latest_manual_mode():
    from custom_components.cosa_v2.control_gateway import CosaControlGateway

    async def scenario():
        client = FakeClient()
        transport = CosaVendorTransport(client, "unit")
        gateway = CosaControlGateway(sender=transport.send, reader=transport.read,
                                     enabled=True, verified_modes={"manual", "auto", "schedule", "off"})
        result = await gateway.apply("unit", desired_mode="manual", desired_setpoint=20.5)
        assert result.accepted
        assert result.confirmed_mode == "manual"
        assert result.confirmed_setpoint == 20.5
    asyncio.run(scenario())


def test_gateway_and_transport_rejection_has_no_command_replay():
    from custom_components.cosa_v2.control_gateway import CosaControlGateway

    async def scenario():
        client = FakeClient()
        client.rejected = "setOption"
        transport = CosaVendorTransport(client, "unit")
        gateway = CosaControlGateway(sender=transport.send, reader=transport.read,
                                     enabled=True, verified_modes={"off"})
        result = await gateway.apply("unit", desired_mode="off", desired_setpoint=None)
        assert result.error == "uncertain_outcome"
        assert client.calls == [("setOption", "frozen")]
    asyncio.run(scenario())
