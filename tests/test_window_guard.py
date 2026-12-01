"""Pure window-guard behavior; no Home Assistant writes."""
from custom_components.cosa_v2.window_guard import WindowGuard


def test_open_requires_5_continuous_seconds():
    guard = WindowGuard(mode="manual", setpoint=22)
    assert guard.on_window_state("off", 0) == []
    assert guard.on_window_state("on", 1) == []
    assert guard.on_tick(5.9) == []
    effects = guard.on_tick(6)
    assert [(e.action, e.mode) for e in effects] == [("apply", "off")]
    assert guard.snapshot()["phase"] == "protected"


def test_open_bounce_restarts_timer():
    guard = WindowGuard(mode="manual", setpoint=22)
    guard.on_window_state("on", 0)
    guard.on_window_state("off", 2)
    guard.on_window_state("on", 3)
    assert guard.on_tick(7.9) == []
    assert [e.mode for e in guard.on_tick(8)] == ["off"]


def test_close_requires_5_seconds_and_restores_latest_desired():
    guard = WindowGuard(mode="manual", setpoint=22)
    guard.on_window_state("on", 0)
    guard.on_tick(5)
    guard.set_desired("auto", 19.5)
    guard.on_window_state("off", 8)
    assert guard.on_tick(12.9) == []
    effects = guard.on_tick(13)
    assert [(e.mode, e.setpoint) for e in effects] == [("auto", 19.5)]


def test_off_requested_while_open_stays_off_on_close():
    guard = WindowGuard(mode="manual", setpoint=22)
    guard.on_window_state("on", 0)
    guard.on_tick(5)
    guard.set_desired("off", None)
    guard.on_window_state("off", 6)
    assert guard.on_tick(11) == []
    assert guard.snapshot()["desired_mode"] == "off"


def test_unavailable_sensor_never_resumes():
    guard = WindowGuard(mode="manual", setpoint=22)
    guard.on_window_state("on", 0)
    guard.on_tick(5)
    guard.on_window_state("unavailable", 6)
    assert guard.on_window_state("off", 7) == []
    assert guard.on_tick(12) == []
    assert guard.snapshot()["phase"] == "uncertain"


def test_snapshot_restoration_never_auto_resumes_until_fresh_sensor_evidence():
    guard = WindowGuard(mode="manual", setpoint=22)
    guard.on_window_state("on", 0)
    guard.on_tick(5)
    guard.set_desired("manual", 24)
    restored = WindowGuard(mode="off", setpoint=None)
    restored.restore(guard.snapshot())
    assert restored.snapshot()["desired_setpoint"] == 24
    assert restored.on_window_state("off", 90) == []
    assert restored.on_tick(120) == []




def test_weekly_schedule_selected_during_open_window_is_restored():
    guard = WindowGuard(mode="manual", setpoint=22)
    guard.on_window_state("on", 0)
    assert [effect.mode for effect in guard.on_tick(5)] == ["off"]
    guard.set_desired("schedule", 21.5)
    assert guard.snapshot()["desired_mode"] == "schedule"
    saved = guard.snapshot()
    guard.on_window_state("off", 7)
    assert [(e.mode, e.setpoint) for e in guard.on_tick(12)] == [("schedule", 21.5)]
    restored = WindowGuard(mode="off", setpoint=None)
    restored.restore(saved)
    assert restored.snapshot()["desired_mode"] == "schedule"

def test_stale_window_observation_does_not_override_newer():
    guard = WindowGuard(mode="manual", setpoint=22)
    guard.on_window_state("on", 10)
    guard.on_window_state("off", 9)
    assert [e.mode for e in guard.on_tick(15)] == ["off"]


def test_reopen_during_close_keeps_protection_without_duplicate_off():
    guard = WindowGuard(mode="manual", setpoint=22)
    guard.on_window_state("on", 0)
    assert [e.mode for e in guard.on_tick(5)] == ["off"]
    guard.on_window_state("off", 6)
    guard.on_window_state("on", 8)
    assert guard.snapshot()["phase"] == "protected"
    assert guard.on_tick(13) == []
    guard.on_window_state("off", 18)
    assert guard.on_tick(22.9) == []
    assert [(e.mode, e.setpoint) for e in guard.on_tick(23)] == [("manual", 22)]
