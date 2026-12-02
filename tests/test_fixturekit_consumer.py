import json
import pytest
from pathlib import Path
from custom_components.cosa_v2.api import CosaPayloadError, parse_endpoint

FIXTURE = Path(__file__).parent / "fixtures" / "cosa-endpoint.json"


def test_published_fixturekit_candidate_preserves_cosa_contract(iot_fixture_check):
    iot_fixture_check(FIXTURE)
    fixture = json.loads(FIXTURE.read_text())
    assert fixture["schema_version"] == 1 and fixture["profile"] == "cosa"
    data = fixture["data"]
    snapshot = parse_endpoint(data, "endpoint-test-1")
    assert snapshot.room_temperature == 21.2
    assert snapshot.target_temperature == 22
    assert snapshot.humidity == 45
    assert snapshot.mode == "manual"
    assert snapshot.combi_state == "on"
    assert set(data["endpoint"]) == {
        "id", "temperature", "humidity", "mode", "option", "homeTemperature", "combiState"
    }


def test_fixturekit_regeneration_is_reproducible():
    from iot_fixturekit import build_fixture
    from iot_fixturekit.audit import audit_json

    sources = FIXTURE.parent.parent / "fixture_sources"
    raw = json.loads((sources / "cosa-endpoint-input.json").read_text())
    policy = json.loads((sources / "cosa-endpoint-policy.json").read_text())
    generated = build_fixture(raw, policy, profile="cosa")
    assert generated == json.loads(FIXTURE.read_text())
    assert set(raw["endpoint"]) - set(generated["data"]["endpoint"]) == {
        "ownerEmail", "authToken", "privateNote"
    }
    assert not audit_json(generated)


def test_temperature_type_drift_is_rejected_but_measurement_changes_are_valid():
    data = json.loads(FIXTURE.read_text())["data"]
    endpoint = data["endpoint"]
    endpoint["temperature"] = 22.2
    assert parse_endpoint(data, "endpoint-test-1").room_temperature == 22.2
    endpoint["temperature"] = "22.2"
    with pytest.raises(CosaPayloadError, match="Invalid temperature type"):
        parse_endpoint(data, "endpoint-test-1")


def test_out_of_order_poll_returns_only_accepted_fixture_snapshot():
    import asyncio
    from dataclasses import replace
    from iot_fixturekit import build_fixture
    from iot_fixturekit.audit import audit_json
    from custom_components.cosa_v2.coordinator import CosaCoordinator

    sources = FIXTURE.parent.parent / "fixture_sources"
    raw = json.loads((sources / "cosa-endpoint-input.json").read_text())
    policy = json.loads((sources / "cosa-endpoint-policy.json").read_text())

    def snapshot(temperature, received_at):
        raw["endpoint"]["temperature"] = temperature
        fixture = build_fixture(raw, policy, profile="cosa")
        assert not audit_json(fixture)
        return replace(parse_endpoint(fixture["data"], "endpoint-test-1"),
                       received_at=received_at)

    newer = snapshot(23.0, 200.0)
    older = snapshot(19.0, 199.0)
    recovered = snapshot(24.0, 201.0)

    class Client:
        def __init__(self):
            self.responses = iter([newer, older, recovered])

        async def async_get_endpoint(self, endpoint_id):
            assert endpoint_id == "endpoint-test-1"
            return next(self.responses)

    coordinator = CosaCoordinator(None, Client(), "endpoint-test-1")
    assert asyncio.run(coordinator.async_refresh_snapshot()) == newer
    accepted_at = coordinator.last_success_wallclock
    assert asyncio.run(coordinator.async_refresh_snapshot()) == newer
    assert coordinator.data == newer
    assert coordinator.last_success == 200.0
    assert coordinator.last_success_wallclock == accepted_at
    assert asyncio.run(coordinator.async_refresh_snapshot()) == recovered
    assert coordinator.data == recovered
