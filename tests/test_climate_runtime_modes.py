"""Cosa V2 maps vendor's real weekly/automatic modes to HA climate modes."""
import importlib
import sys
import time
from enum import Enum, IntFlag
from types import ModuleType, SimpleNamespace

import pytest

from custom_components.cosa_v2.models import EndpointSnapshot


@pytest.mark.parametrize(
    ("vendor_mode", "vendor_option", "expected"),
    [
        ("schedule", "sleep", "auto"),
        ("auto", "home", "auto"),
        ("manual", "home", "heat"),
        ("schedule", "frozen", "off"),
    ],
)
def test_vendor_mode_is_visible_as_supported_ha_mode(monkeypatch, vendor_mode, vendor_option, expected):
    # Re-import with synthetic HA classes for this test only; do not leave
    # the package attribute pointing at the synthetic module for later tests.
    from custom_components import cosa_v2 as integration_pkg
    real_climate = importlib.import_module("custom_components.cosa_v2.climate")
    monkeypatch.setattr(integration_pkg, "climate", real_climate)

    class HVACMode(Enum):
        HEAT = "heat"
        OFF = "off"
        AUTO = "auto"

    class ClimateEntityFeature(IntFlag):
        NOTHING = 0

    homeassistant = ModuleType("homeassistant")
    homeassistant.__path__ = []
    components = ModuleType("homeassistant.components")
    components.__path__ = []
    climate = ModuleType("homeassistant.components.climate")
    climate.ClimateEntity = type("ClimateEntity", (), {"hvac_modes": property(lambda self: self._attr_hvac_modes)})
    climate.ClimateEntityFeature = ClimateEntityFeature
    climate.HVACMode = HVACMode
    constants = ModuleType("homeassistant.const")
    constants.UnitOfTemperature = SimpleNamespace(CELSIUS="°C")
    for name, mod in (
        ("homeassistant", homeassistant),
        ("homeassistant.components", components),
        ("homeassistant.components.climate", climate),
        ("homeassistant.const", constants),
    ):
        monkeypatch.setitem(sys.modules, name, mod)

    # Import the actual integration climate class, not a copied mapping.
    monkeypatch.delitem(sys.modules, "custom_components.cosa_v2.climate", raising=False)
    module = importlib.import_module("custom_components.cosa_v2.climate")
    snapshot = EndpointSnapshot(
        device_id="unit-device", room_temperature=22.1, target_temperature=21.0,
        humidity=54.0, mode=vendor_mode, option=vendor_option,
        combi_state="off", received_at=time.monotonic(),
    )
    coordinator = SimpleNamespace(
        endpoint_id="unit-device", data=snapshot, is_fresh=lambda now: True,
    )
    entity = module.CosaV2Climate(coordinator, "Unit Cosa")
    assert HVACMode.AUTO in entity.hvac_modes
    assert entity.hvac_mode.value == expected
