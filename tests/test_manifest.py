"""The custom integration must remain isolated from the installed Cosa integration."""

import json
from pathlib import Path


def test_manifest_domain_is_cosa_v2() -> None:
    root = Path(__file__).resolve().parents[1]
    manifest_path = root / "custom_components" / "cosa_v2" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["domain"] == "cosa_v2"
    assert manifest["config_flow"] is True
    assert manifest["iot_class"] == "cloud_polling"
