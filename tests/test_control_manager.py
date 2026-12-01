import asyncio

from custom_components.cosa_v2.control_manager import CosaControlManager


class FakeGateway:
    def __init__(self):
        self.calls = []
    async def apply(self, endpoint_id, *, desired_mode, desired_setpoint):
        self.calls.append((desired_mode, desired_setpoint))
        return type("Receipt", (), {"accepted": True, "error": None})()


def test_open_off_and_latest_closed_selection():
    async def scenario():
        gateway = FakeGateway()
        snapshots = []
        async def save(state):
            snapshots.append(dict(state))
        manager = CosaControlManager(endpoint_id="device", gateway=gateway, persist=save, enabled=True, initial_mode="manual", initial_setpoint=22)
        await manager.observe_window("on", 0)
        await manager.tick(4.9)
        assert gateway.calls == []
        await manager.tick(5)
        await manager.request("auto", 19.5)
        assert gateway.calls == [("off", None)]
        assert snapshots[-1]["desired_mode"] == "auto"
        await manager.observe_window("off", 6)
        await manager.tick(10.9)
        assert gateway.calls == [("off", None)]
        await manager.tick(11)
        assert gateway.calls == [("off", None), ("auto", None)]
        assert manager.status["desired_setpoint"] == 19.5
    asyncio.run(scenario())


def test_desired_persisted_before_any_command():
    async def scenario():
        gateway = FakeGateway()
        snapshots = []
        async def save(state):
            snapshots.append(dict(state))
            assert not gateway.calls
        manager = CosaControlManager(endpoint_id="device", gateway=gateway, persist=save, enabled=True, initial_mode="manual", initial_setpoint=22)
        await manager.observe_window("off", 0)
        await manager.request("manual", 23)
        assert snapshots[-1]["desired_setpoint"] == 23
        assert gateway.calls == [("manual", 23)]
    asyncio.run(scenario())


def test_disabled_manager_persists_but_never_calls_gateway():
    async def scenario():
        gateway = FakeGateway()
        snapshots = []
        async def save(state):
            snapshots.append(dict(state))
        manager = CosaControlManager(endpoint_id="device", gateway=gateway, persist=save, enabled=False, initial_mode="manual", initial_setpoint=22)
        await manager.observe_window("on", 0)
        await manager.tick(5)
        await manager.request("manual", 24)
        assert snapshots[-1]["desired_setpoint"] == 24
        assert gateway.calls == []
    asyncio.run(scenario())


def test_restored_state_never_auto_reactivates_on_first_closed_event():
    async def scenario():
        gateway = FakeGateway()
        async def save(state):
            pass
        manager = CosaControlManager(endpoint_id="device", gateway=gateway, persist=save, enabled=True, initial_mode="manual", initial_setpoint=22)
        await manager.restore({"desired_mode": "manual", "desired_setpoint": 24, "generation": 2})
        await manager.observe_window("off", 0)
        await manager.tick(31)
        assert gateway.calls == []
    asyncio.run(scenario())


def test_failed_off_blocks_automatic_resume():
    async def scenario():
        class RejectOffGateway(FakeGateway):
            async def apply(self, endpoint_id, *, desired_mode, desired_setpoint):
                self.calls.append((desired_mode, desired_setpoint))
                accepted = desired_mode != "off"
                return type("Receipt", (), {"accepted": accepted, "error": None if accepted else "uncertain_outcome"})()
        gateway = RejectOffGateway()
        async def save(state):
            pass
        manager = CosaControlManager(endpoint_id="device", gateway=gateway, persist=save, enabled=True, initial_mode="manual", initial_setpoint=22)
        await manager.observe_window("on", 0)
        await manager.tick(5)
        await manager.observe_window("off", 6)
        await manager.tick(11)
        assert gateway.calls == [("off", None)]
        assert manager.status["last_error"] == "uncertain_outcome"
    asyncio.run(scenario())

def test_idle_window_ticks_do_not_write_storage_every_second():
    async def scenario():
        snapshots = []

        async def save(state):
            snapshots.append(dict(state))

        manager = CosaControlManager(
            endpoint_id="device", gateway=FakeGateway(), persist=save,
            enabled=False, initial_mode="manual", initial_setpoint=22,
        )
        await manager.observe_window("off", 0)
        for second in range(1, 20):
            await manager.tick(second)
        assert snapshots == []

        await manager.observe_window("on", 20)
        assert snapshots[-1]["phase"] == "opening"
        writes = len(snapshots)
        for second in range(21, 25):
            await manager.tick(second)
        assert len(snapshots) == writes

        await manager.tick(25)
        assert snapshots[-1]["phase"] == "protected"
        assert len(snapshots) == writes + 1

    asyncio.run(scenario())
