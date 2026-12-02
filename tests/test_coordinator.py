"""Coordinator must never consider failed polls to be fresh telemetry."""
import asyncio
from dataclasses import replace

import pytest

from custom_components.cosa_v2.coordinator import CosaCoordinator, retry_delay
from custom_components.cosa_v2.api import CosaTransientError
from custom_components.cosa_v2.models import EndpointSnapshot


class FakeApi:
    def __init__(self, values):
        self.values = iter(values)
        self.calls = 0

    async def async_get_endpoint(self, endpoint_id):
        self.calls += 1
        result = next(self.values)
        if isinstance(result, Exception):
            raise result
        return result


def state(at=100.0):
    return EndpointSnapshot("device1", 21.0, 22.0, 44.0, "manual", "home", "on", at)


def test_starts_unavailable_until_validated():
    coordinator = CosaCoordinator(None, FakeApi([]), "device1")
    assert coordinator.data is None
    assert coordinator.is_fresh(0) is False


def test_success_updates_verified_state_and_freshness():
    coordinator = CosaCoordinator(None, FakeApi([state()]), "device1")
    asyncio.run(coordinator.async_refresh_snapshot())
    assert coordinator.data == state()
    assert coordinator.is_fresh(219.9) is True
    assert coordinator.is_fresh(220.0) is False


def test_failed_poll_never_resets_freshness_deadline():
    api = FakeApi([state(), CosaTransientError("cloud outage")])
    coordinator = CosaCoordinator(None, api, "device1")
    asyncio.run(coordinator.async_refresh_snapshot())
    with pytest.raises(CosaTransientError):
        asyncio.run(coordinator.async_refresh_snapshot())
    assert coordinator.data == state()
    assert coordinator.is_fresh(221.0) is False
    assert coordinator.consecutive_failures == 1


def test_valid_refresh_after_outage_recovers():
    api = FakeApi([CosaTransientError("offline"), state(250.0)])
    coordinator = CosaCoordinator(None, api, "device1")
    with pytest.raises(CosaTransientError):
        asyncio.run(coordinator.async_refresh_snapshot())
    assert coordinator.data is None
    asyncio.run(coordinator.async_refresh_snapshot())
    assert coordinator.is_fresh(251.0)
    assert coordinator.consecutive_failures == 0


def test_invalid_push_identity_cannot_replace_snapshot():
    coordinator = CosaCoordinator(None, FakeApi([]), "device1")
    assert coordinator.apply_update(state(100.0)) is True
    assert coordinator.apply_update(replace(state(101.0), device_id="other")) is False
    assert coordinator.data == state(100.0)


def test_out_of_order_event_cannot_replace_fresh_snapshot():
    coordinator = CosaCoordinator(None, FakeApi([]), "device1")
    assert coordinator.apply_update(state(200.0)) is True
    assert coordinator.apply_update(state(199.0)) is False
    assert coordinator.data == state(200.0)


def test_retry_delay_is_capped_and_supports_server_retry_after():
    assert retry_delay(1, jitter=0.0) == 5.0
    assert retry_delay(7, jitter=0.0) == 120.0
    assert retry_delay(2, retry_after=45.0, jitter=0.0) == 45.0
    assert retry_delay(2, retry_after=999.0, jitter=0.0) == 120.0


def test_only_accepted_fresh_snapshot_advances_auditable_wallclock(monkeypatch):
    import custom_components.cosa_v2.coordinator as module
    from types import SimpleNamespace

    tick = {"wall": 1_600_000_000.0}
    monkeypatch.setattr(module, "time", SimpleNamespace(time=lambda: tick["wall"]), raising=False)
    api = FakeApi([state(100), CosaTransientError("outage"), state(99), state(140)])
    coordinator = CosaCoordinator(None, api, "device1")
    assert coordinator.last_success_wallclock is None
    asyncio.run(coordinator.async_refresh_snapshot())
    assert coordinator.last_success_wallclock == 1_600_000_000.0
    tick["wall"] = 1_600_000_030.0
    with pytest.raises(CosaTransientError):
        asyncio.run(coordinator.async_refresh_snapshot())
    assert coordinator.last_success_wallclock == 1_600_000_000.0
    # A duplicate/stale snapshot cannot claim a fresh successful read.
    asyncio.run(coordinator.async_refresh_snapshot())
    assert coordinator.last_success_wallclock == 1_600_000_000.0
    asyncio.run(coordinator.async_refresh_snapshot())
    assert coordinator.last_success_wallclock == 1_600_000_030.0


def test_shutdown_during_refresh_does_not_return_unaccepted_snapshot():
    async def check():
        started = asyncio.Event()
        release = asyncio.Event()

        class PendingApi:
            async def async_get_endpoint(self, endpoint_id):
                started.set()
                await release.wait()
                return state()

        coordinator = CosaCoordinator(None, PendingApi(), "device1")
        task = asyncio.create_task(coordinator.async_refresh_snapshot())
        await started.wait()
        await coordinator.async_shutdown()
        release.set()
        with pytest.raises(RuntimeError, match="shut down"):
            await task
        assert coordinator.data is None
        assert coordinator.last_success is None

    asyncio.run(check())
