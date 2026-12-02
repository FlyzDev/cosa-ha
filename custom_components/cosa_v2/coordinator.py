"""Single source of validated state and freshness for Cosa V2."""
from __future__ import annotations

import random
import time
from typing import TYPE_CHECKING

from .models import EndpointSnapshot

if TYPE_CHECKING:
    from .api import CosaApiClient


def retry_delay(failures: int, *, retry_after: float | None = None, jitter: float = 0.2) -> float:
    """Bounded exponential delay, honoring sanitized server Retry-After seconds."""
    base = min(120.0, 5.0 * 2 ** max(0, min(failures - 1, 16)))
    if retry_after is not None:
        base = min(120.0, max(base, max(0.0, retry_after)))
    if jitter:
        base = max(1.0, min(120.0, base * random.uniform(1.0 - jitter, 1.0 + jitter)))
    return base


class CosaCoordinator:
    """Reconciles full snapshots and strictly ordered optional push events."""

    def __init__(self, hass, client: CosaApiClient, endpoint_id: str, stale_after_seconds: float = 120) -> None:
        if stale_after_seconds <= 0:
            raise ValueError("stale_after_seconds must be positive")
        self.hass = hass
        self.client = client
        self.endpoint_id = endpoint_id
        self.stale_after_seconds = stale_after_seconds
        self.data: EndpointSnapshot | None = None
        self.last_success: float | None = None
        self.last_success_wallclock: float | None = None
        self.last_error: str | None = None
        self.consecutive_failures = 0
        self._closed = False

    async def async_refresh_snapshot(self) -> EndpointSnapshot:
        if self._closed:
            raise RuntimeError("Coordinator is shut down")
        try:
            snapshot = await self.client.async_get_endpoint(self.endpoint_id)
            if snapshot.device_id != self.endpoint_id:
                raise ValueError("Endpoint identity mismatch")
        except Exception as error:
            self.consecutive_failures += 1
            self.last_error = type(error).__name__
            raise
        if self._closed:
            raise RuntimeError("Coordinator is shut down")
        self.apply_update(snapshot)
        self.consecutive_failures = 0
        self.last_error = None
        # A rejected out-of-order response must not escape to HA's coordinator.
        assert self.data is not None
        return self.data

    def apply_update(self, snapshot: EndpointSnapshot) -> bool:
        if self._closed or snapshot.device_id != self.endpoint_id:
            return False
        if self.data is not None and snapshot.received_at <= self.data.received_at:
            return False
        self.data = snapshot
        self.last_success = snapshot.received_at
        # Recorder-visible evidence advances only on a newly accepted snapshot.
        self.last_success_wallclock = time.time()
        return True

    def is_fresh(self, now: float) -> bool:
        return bool(self.data is not None and 0 <= now - self.data.received_at < self.stale_after_seconds)

    async def async_shutdown(self) -> None:
        self._closed = True
