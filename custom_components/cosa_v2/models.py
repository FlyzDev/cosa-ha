"""Validated snapshots of Cosa endpoint state."""
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class EndpointSnapshot:
    device_id: str
    room_temperature: float
    target_temperature: float | None
    humidity: float | None
    mode: str | None
    option: str | None
    combi_state: str | None
    received_at: float
