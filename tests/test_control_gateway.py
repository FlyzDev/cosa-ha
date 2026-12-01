"""Contract tests for the disabled-by-default Cosa control gateway."""
import asyncio

from custom_components.cosa_v2.control_gateway import CosaControlGateway


def test_disabled_gateway_never_sends():
    calls = []
    async def sender(mode, setpoint):
        calls.append(mode)
        return {"ok": 1}
    async def reader():
        return ("off", None)
    gateway = CosaControlGateway(sender=sender, reader=reader)
    result = asyncio.run(gateway.apply("device", desired_mode="off", desired_setpoint=None))
    assert not result.accepted
    assert calls == []


def test_unknown_mode_rejected_without_network():
    calls = []
    async def sender(mode, setpoint):
        calls.append(mode)
        return {"ok": 1}
    async def reader():
        return ("off", None)
    gateway = CosaControlGateway(sender=sender, reader=reader, enabled=True, verified_modes={"off"})
    result = asyncio.run(gateway.apply("device", desired_mode="heat_now", desired_setpoint=22))
    assert not result.accepted
    assert calls == []


def test_http_200_style_body_rejection_not_success():
    async def sender(mode, setpoint):
        return {"ok": 0}
    async def reader():
        raise AssertionError("No snapshot on rejection")
    gateway = CosaControlGateway(sender=sender, reader=reader, enabled=True, verified_modes={"off"})
    result = asyncio.run(gateway.apply("device", desired_mode="off", desired_setpoint=None))
    assert not result.accepted
    assert result.error == "vendor_rejected"


def test_uncertain_write_is_not_replayed():
    calls = []
    async def sender(mode, setpoint):
        calls.append(1)
        raise TimeoutError()
    async def reader():
        raise AssertionError("No snapshot after uncertain response")
    gateway = CosaControlGateway(sender=sender, reader=reader, enabled=True, verified_modes={"off"})
    result = asyncio.run(gateway.apply("device", desired_mode="off", desired_setpoint=None))
    assert not result.accepted
    assert result.error == "uncertain_outcome"
    assert len(calls) == 1


def test_snapshot_mismatch_is_not_success():
    async def sender(mode, setpoint):
        return {"ok": 1}
    async def reader():
        return ("manual", 21)
    gateway = CosaControlGateway(sender=sender, reader=reader, enabled=True, verified_modes={"off"})
    result = asyncio.run(gateway.apply("device", desired_mode="off", desired_setpoint=None))
    assert not result.accepted
    assert result.error == "snapshot_mismatch"


def test_same_device_calls_serialized():
    async def scenario():
        concurrent = 0
        maximum = 0
        async def sender(mode, setpoint):
            nonlocal concurrent, maximum
            concurrent += 1
            maximum = max(maximum, concurrent)
            await asyncio.sleep(0.01)
            concurrent -= 1
            return {"ok": 1}
        async def reader():
            return ("off", None)
        gateway = CosaControlGateway(sender=sender, reader=reader, enabled=True, verified_modes={"off"})
        results = await asyncio.gather(*(gateway.apply("device", desired_mode="off", desired_setpoint=None) for _ in range(3)))
        assert all(result.accepted for result in results)
        assert maximum == 1
    asyncio.run(scenario())
