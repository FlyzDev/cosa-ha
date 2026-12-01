"""Cosa V2 Home Assistant entry lifecycle; no thermostat writes."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
import logging
import time
from typing import TYPE_CHECKING

from .api import (
    CosaApiClient,
    CosaAuthError,
    CosaPayloadError,
    CosaRejectedError,
    CosaTransientError,
)
from .const import API_BASE_URL
from .coordinator import CosaCoordinator

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

try:
    from homeassistant.helpers.aiohttp_client import async_get_clientsession
    from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
except ModuleNotFoundError as exc:
    if exc.name != "homeassistant":
        raise
    # Permit standalone protocol/coordinator unit tests without HA installed.
    async_get_clientsession = None
    DataUpdateCoordinator = None
    UpdateFailed = None

_LOGGER = logging.getLogger(__name__)
PLATFORMS: tuple[str, ...] = ("climate", "sensor")


@dataclass(slots=True)
class CosaRuntime:
    """HA manages the shared HTTP session; V2 owns coordinator lifecycle."""

    client: CosaApiClient
    coordinator: CosaCoordinator
    update_coordinator: DataUpdateCoordinator
    passive_guard: object | None = None


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Reconcile device state via HA's scheduler with 120s stale-data expiry."""
    from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady

    client = CosaApiClient(
        session=async_get_clientsession(hass),
        base_url=API_BASE_URL,
        token=entry.data["auth_token"],
    )
    coordinator = CosaCoordinator(hass, client, entry.data["device_id"])

    async def async_update():
        try:
            return await coordinator.async_refresh_snapshot()
        except CosaAuthError as exc:
            raise ConfigEntryAuthFailed("Cosa authentication expired") from exc
        except (CosaTransientError, CosaPayloadError, CosaRejectedError) as exc:
            if coordinator.data is not None and coordinator.is_fresh(time.monotonic()):
                return coordinator.data
            raise UpdateFailed("Cosa snapshot is unavailable or stale") from exc

    updates = DataUpdateCoordinator(
        hass,
        _LOGGER,
        name=f"Cosa V2 {entry.data['device_id']}",
        update_method=async_update,
        update_interval=timedelta(seconds=30),
    )

    try:
        await updates.async_config_entry_first_refresh()
    except (ConfigEntryAuthFailed, ConfigEntryNotReady):
        await updates.async_shutdown()
        await coordinator.async_shutdown()
        raise

    entry.runtime_data = CosaRuntime(
        client=client, coordinator=coordinator, update_coordinator=updates
    )
    try:
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    except Exception:
        await updates.async_shutdown()
        await coordinator.async_shutdown()
        raise
    # Optional passive monitor; no household-specific entity is assumed.
    # Until a public configuration UI exists, the monitor is off by default.
    if not getattr(entry, "options", {}).get("window_entity"):
        return True
    try:
        from .ha_window_guard import PassiveWindowGuard
        guard = PassiveWindowGuard(hass, entry)
        await guard.async_start()
        entry.runtime_data.passive_guard = guard
        if getattr(entry, "entry_id", None) and guard.manager is not None:
            from .ha_preview import register_preview_service
            register_preview_service(hass, entry.entry_id, guard.manager)
        # The sensor platform is forwarded before passive_guard is attached.
        # A restored, fail-closed state may never change on a closed-window
        # observation; explicitly publish the initial state after attachment.
        hass.bus.async_fire("cosa_v2_guard_updated", {"entry_id": entry.entry_id})
    except Exception:
        _LOGGER.exception("Could not start passive window monitor")
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload entity subscriptions and cancel HA-owned periodic callbacks."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        if entry.runtime_data.passive_guard is not None:
            if getattr(entry, "entry_id", None):
                from .ha_preview import unregister_preview_service
                unregister_preview_service(hass, entry.entry_id)
            await entry.runtime_data.passive_guard.async_stop()
        await entry.runtime_data.update_coordinator.async_shutdown()
        await entry.runtime_data.coordinator.async_shutdown()
    return unloaded