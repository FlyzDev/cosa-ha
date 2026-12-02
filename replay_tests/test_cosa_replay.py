"""Offline VCR.py integration through the actual read-only Cosa API client."""
import asyncio
import json
from pathlib import Path
from unittest.mock import patch

import aiohttp
import pytest
import vcr
from vcr.errors import CannotOverwriteExistingCassetteException

from custom_components.cosa_v2.api import (
    API_GET_ENDPOINT, CosaApiClient, CosaAuthError, CosaPayloadError,
    CosaTransientError, CosaRejectedError,
)
from replay_contract import reviewed_json_frame, fault_frame

BASE = "https://device.example.invalid"
DEVICE = "endpoint-test-1"
SOURCES = Path(__file__).resolve().parents[1] / "tests" / "fixture_sources"


def projected():
    raw = json.loads((SOURCES / "cosa-endpoint-input.json").read_text())
    policy = json.loads((SOURCES / "cosa-endpoint-policy.json").read_text())
    return json.loads(reviewed_json_frame(raw, policy, profile="cosa").body)


def interaction(status, body):
    return {
        "request": {
            "method": "POST", "uri": BASE + API_GET_ENDPOINT,
            "body": {"endpoint": DEVICE},
            "headers": {"Content-Type": ["application/json"]},
        },
        "response": {
            "status": {"code": status, "message": str(status)},
            "headers": {"Content-Type": ["application/json"]},
            "body": {"string": body},
        },
    }


async def run_case(path, responses, expectations, device=DEVICE):
    path.write_text(json.dumps({"version": 1, "interactions": responses}))
    original = path.read_bytes()
    with patch("socket.getaddrinfo", side_effect=AssertionError("Unexpected DNS")), \
         patch("socket.socket.connect", side_effect=AssertionError("Unexpected socket connect")), \
         vcr.use_cassette(str(path), serializer="json", record_mode="none",
                          match_on=("method", "uri", "body"),
                          allow_playback_repeats=False) as tape:
        async with aiohttp.ClientSession() as session:
            api = CosaApiClient(session, BASE, "synthetic-demo")
            for expected in expectations:
                if isinstance(expected, type) and issubclass(expected, Exception):
                    with pytest.raises(expected):
                        await api.async_get_endpoint(device)
                else:
                    snapshot = await api.async_get_endpoint(device)
                    assert snapshot.room_temperature == expected
                    assert snapshot.device_id == DEVICE
        assert tape.play_count == len(responses)
        assert tape.all_played
    assert path.read_bytes() == original


def test_projected_snapshot(tmp_path):
    asyncio.run(run_case(tmp_path / "case.json",
                         [interaction(200, json.dumps(projected()))], [21.2]))


@pytest.mark.parametrize("status,expected", [
    (401, CosaAuthError), (403, CosaAuthError),
    (429, CosaTransientError), (503, CosaTransientError),
    (404, CosaRejectedError),
])
def test_http_error_mapping(tmp_path, status, expected):
    asyncio.run(run_case(tmp_path / "case.json",
                         [interaction(status, "{}")], [expected]))


def test_invalid_json(tmp_path):
    fault = fault_frame("malformed-json")
    asyncio.run(run_case(tmp_path / "case.json",
                         [interaction(fault.status, fault.body)], [CosaPayloadError]))


def test_type_drift(tmp_path):
    payload = projected()
    payload["endpoint"]["temperature"] = "21.2"
    asyncio.run(run_case(tmp_path / "case.json",
                         [interaction(200, json.dumps(payload))], [CosaPayloadError]))


def test_transient_failure_then_recovery(tmp_path):
    fault = fault_frame("unavailable")
    asyncio.run(run_case(tmp_path / "case.json",
                         [interaction(fault.status, fault.body),
                          interaction(200, json.dumps(projected()))],
                         [CosaTransientError, 21.2]))


def test_wrong_request_body_cannot_replay(tmp_path):
    path = tmp_path / "case.json"
    path.write_text(json.dumps({"version": 1, "interactions": [
        interaction(200, json.dumps(projected()))]}))
    original = path.read_bytes()

    async def attempt():
        with patch("socket.getaddrinfo", side_effect=AssertionError("Unexpected DNS")), \
             patch("socket.socket.connect", side_effect=AssertionError("Unexpected connect")), \
             vcr.use_cassette(str(path), serializer="json", record_mode="none",
                              match_on=("method", "uri", "body"),
                          allow_playback_repeats=False) as tape:
            async with aiohttp.ClientSession() as session:
                api = CosaApiClient(session, BASE, "synthetic-demo")
                with pytest.raises(CannotOverwriteExistingCassetteException):
                    await api.async_get_endpoint("different-test-device")
            assert tape.play_count == 0
        assert path.read_bytes() == original

    asyncio.run(attempt())
