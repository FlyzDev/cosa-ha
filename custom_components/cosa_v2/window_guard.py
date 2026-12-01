"""Pure desired-vs-effective policy for the optional contact sensor.

No I/O or device calls in this module. A Home Assistant manager must persist
snapshot() before executing any returned GuardEffect.
"""
from dataclasses import dataclass
from math import isfinite


SUPPORTED_MODES = frozenset({"manual", "auto", "schedule", "off"})


@dataclass(frozen=True)
class GuardEffect:
    action: str
    mode: str
    setpoint: float | None
    generation: int


class WindowGuard:
    """Fail-closed debounce engine; 'on' means Tapo contact is open."""

    def __init__(self, *, mode: str, setpoint: float | None, debounce: float = 5.0):
        if mode not in SUPPORTED_MODES:
            raise ValueError("Unsupported desired mode")
        if setpoint is not None and (not isfinite(setpoint) or not 5 <= setpoint <= 35):
            raise ValueError("Invalid desired temperature")
        self.desired_mode = mode
        self.desired_setpoint = setpoint
        self.debounce = debounce
        self.phase = "normal"
        self.sensor = "unknown"
        self.since: float | None = None
        self.last_observation: float | None = None
        self.generation = 0

    def _effect(self, mode: str, setpoint: float | None) -> GuardEffect:
        self.generation += 1
        return GuardEffect("apply", mode, setpoint, self.generation)

    def on_window_state(self, state: str, observed_at: float) -> list[GuardEffect]:
        if not isfinite(observed_at):
            raise ValueError("Invalid event timestamp")
        if self.last_observation is not None and observed_at < self.last_observation:
            return []
        self.last_observation = observed_at
        if state not in {"on", "off"}:
            self.sensor = "unknown"
            self.since = None
            self.phase = "uncertain"
            return []
        if self.phase == "uncertain":
            # After restart/sensor fault a closed sample is not enough to resume.
            # A fresh open phase permits enforcing Off again.
            if state == "on":
                self.phase = "opening"
                self.sensor = "on"
                self.since = observed_at
            return []
        if state == self.sensor:
            return []
        self.sensor = state
        self.since = observed_at
        if state == "on":
            if self.phase in {"protected", "closing"}:
                # A brief close followed by reopen must not send a second Off.
                self.phase = "protected"
                self.since = None
            else:
                self.phase = "opening"
        else:
            self.phase = "closing" if self.phase == "protected" else "normal"
        return []

    def on_tick(self, now: float) -> list[GuardEffect]:
        if not isfinite(now):
            raise ValueError("Invalid timestamp")
        if self.since is None or now - self.since < self.debounce:
            return []
        if self.phase == "opening" and self.sensor == "on":
            self.phase = "protected"
            self.since = None
            return [self._effect("off", None)]
        if self.phase == "closing" and self.sensor == "off":
            self.phase = "normal"
            self.since = None
            if self.desired_mode == "off":
                return []
            return [self._effect(self.desired_mode, self.desired_setpoint)]
        return []

    def set_desired(self, mode: str, setpoint: float | None) -> list[GuardEffect]:
        if mode not in SUPPORTED_MODES:
            raise ValueError("Unsupported mode")
        if setpoint is not None and (not isfinite(setpoint) or not 5 <= setpoint <= 35):
            raise ValueError("Invalid setpoint")
        self.desired_mode = mode
        self.desired_setpoint = setpoint
        if self.phase == "normal" and self.sensor == "off":
            return [self._effect(mode, setpoint)]
        return []

    def snapshot(self) -> dict:
        return {
            "desired_mode": self.desired_mode,
            "desired_setpoint": self.desired_setpoint,
            "phase": self.phase,
            "generation": self.generation,
        }

    def restore(self, snapshot: dict) -> None:
        mode = snapshot["desired_mode"]
        setpoint = snapshot.get("desired_setpoint")
        if mode not in SUPPORTED_MODES:
            raise ValueError("Unsupported saved mode")
        if setpoint is not None and (not isfinite(setpoint) or not 5 <= setpoint <= 35):
            raise ValueError("Invalid saved setpoint")
        self.desired_mode = mode
        self.desired_setpoint = setpoint
        self.generation = int(snapshot.get("generation", 0))
        self.phase = "uncertain"
        self.sensor = "unknown"
        self.since = None
        self.last_observation = None
