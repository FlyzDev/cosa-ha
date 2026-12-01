"""Optional HA service for PREVIEW-ONLY Cosa V2 desired state.

Explicitly never sends heat commands. All registered managers must remain
physically disabled; PreviewServiceRegistry enforces that at invocation.
"""
from __future__ import annotations

from .preview_service import PreviewServiceRegistry

DOMAIN = "cosa_v2"
SERVICE = "set_desired_preview"
DATA_KEY = "_cosa_v2_desired_preview_registry"
EVENT_UPDATED = "cosa_v2_preview_updated"


def register_preview_service(hass, entry_id: str, manager) -> bool:
    if not hasattr(hass, "data") or not hasattr(hass, "services"):
        return False
    registry = hass.data.get(DATA_KEY)
    if registry is None:
        registry = PreviewServiceRegistry()
        hass.data[DATA_KEY] = registry
    registry.register(entry_id, manager)

    if not hass.services.has_service(DOMAIN, SERVICE):
        async def async_handle(call):
            fields = call.data
            result = await registry.request(
                entry_id=fields.get("entry_id"),
                mode=fields.get("mode"),
                temperature=fields.get("temperature"),
            )
            if hasattr(hass, "bus"):
                hass.bus.async_fire(
                    EVENT_UPDATED,
                    {"entry_id": fields.get("entry_id"), "phase": result["phase"]},
                )
        hass.services.async_register(DOMAIN, SERVICE, async_handle)
    return True


def unregister_preview_service(hass, entry_id: str) -> None:
    if not hasattr(hass, "data") or not hasattr(hass, "services"):
        return
    registry = hass.data.get(DATA_KEY)
    if registry is None:
        return
    registry.unregister(entry_id)
    if not registry.count:
        hass.services.async_remove(DOMAIN, SERVICE)
        hass.data.pop(DATA_KEY, None)
