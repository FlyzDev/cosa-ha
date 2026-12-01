"""Contract tests for read-only Cosa API responses."""

import asyncio
import json
from collections.abc import Mapping

import pytest

from custom_components.cosa_v2.api import (
    CosaApiClient,
    CosaAuthError,
    CosaPayloadError,
    CosaRejectedError,
    CosaTransientError,
)

DEVICE = "endpoint-test-1"


class FakeResponse:
    def __init__(self, body: object, status: int = 200) -> None:
        self.body, self.status = body, status

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def json(self, **kwargs):
        if isinstance(self.body, BaseException):
            raise self.body
        return self.body


class FakeSession:
    def __init__(self, body: object, status: int = 200, error: Exception | None = None):
        self.body, self.status, self.error = body, status, error
        self.calls = []

    def post(self, url: str, **kwargs):
        self.calls.append((url, kwargs))
        if self.error:
            raise self.error
        return FakeResponse(self.body, self.status)


def client(body: object, status: int = 200, error: Exception | None = None):
    session = FakeSession(body, status, error)
    return CosaApiClient(session=session, base_url="https://kiwi.cosa.com.tr", token="secret"), session


def good_endpoint() -> dict:
    return {"id": DEVICE, "temperature": 21.2, "humidity": 45, "mode": "manual", "option": "home", "homeTemperature": 22, "combiState": "on"}


def test_get_endpoint_normalizes_valid_snapshot():
    api, session = client({"ok": 1, "endpoint": good_endpoint()})
    snapshot = asyncio.run(api.async_get_endpoint(DEVICE))
    assert snapshot.device_id == DEVICE
    assert snapshot.room_temperature == 21.2
    assert snapshot.target_temperature == 22.0
    assert session.calls[0][1]["headers"] == {"authToken": "secret"}
    assert session.calls[0][1]["json"] == {"endpoint": DEVICE}


def test_get_endpoint_rejects_ok_zero_even_with_http_200():
    api, _ = client({"ok": 0, "error": "temporary"})
    with pytest.raises(CosaRejectedError):
        asyncio.run(api.async_get_endpoint(DEVICE))


def test_get_endpoint_requires_endpoint():
    api, _ = client({"ok": 1})
    with pytest.raises(CosaPayloadError):
        asyncio.run(api.async_get_endpoint(DEVICE))


def test_get_endpoint_rejects_wrong_device():
    payload = good_endpoint()
    payload["id"] = "different"
    api, _ = client({"ok": 1, "endpoint": payload})
    with pytest.raises(CosaPayloadError):
        asyncio.run(api.async_get_endpoint(DEVICE))


def test_get_endpoint_rejects_bad_json():
    api, _ = client(json.JSONDecodeError("bad", "x", 0))
    with pytest.raises(CosaPayloadError):
        asyncio.run(api.async_get_endpoint(DEVICE))


def test_get_endpoint_maps_http_401_to_auth_error():
    api, _ = client({"ok": 0}, status=401)
    with pytest.raises(CosaAuthError):
        asyncio.run(api.async_get_endpoint(DEVICE))


def test_get_endpoint_maps_timeout_to_transient_error():
    api, _ = client(None, error=TimeoutError("slow"))
    with pytest.raises(CosaTransientError):
        asyncio.run(api.async_get_endpoint(DEVICE))


def test_login_rejects_expired_or_missing_token():
    api, _ = client({"ok": 0, "errorCode": 104})
    with pytest.raises(CosaAuthError):
        asyncio.run(api.async_login("example@invalid.test", "secret"))


def test_login_returns_verified_auth_token():
    api, _ = client({"ok": 1, "authToken": "issued"})
    assert asyncio.run(api.async_login("example@invalid.test", "secret")) == "issued"


def test_get_endpoint_rejects_nan_temperature():
    payload = good_endpoint()
    payload["temperature"] = float("nan")
    api, _ = client({"ok": 1, "endpoint": payload})
    with pytest.raises(CosaPayloadError):
        asyncio.run(api.async_get_endpoint(DEVICE))


def test_http_429_is_transient():
    api, _ = client({"ok": 0}, status=429)
    with pytest.raises(CosaTransientError):
        asyncio.run(api.async_get_endpoint(DEVICE))


def test_missing_auth_token_does_not_return_success():
    api, _ = client({"ok": 1})
    with pytest.raises(CosaAuthError):
        asyncio.run(api.async_login("example@invalid.test", "secret"))

def test_list_endpoints_validates_and_returns_device_choices():
    api, session = client({"ok": 1, "endpoints": [{"id": "device-one", "name": "Salon"}, {"id": "device-two", "name": "Yatak Odasi"}]})
    session.get = session.post
    devices = asyncio.run(api.async_list_endpoints())
    assert devices == [("device-one", "Salon"), ("device-two", "Yatak Odasi")]
    assert session.calls[-1][0].endswith("/api/endpoints/getEndpoints/")
    assert session.calls[-1][1]["headers"] == {"authToken": "secret"}


def test_list_endpoints_rejects_missing_list():
    api, session = client({"ok": 1})
    session.get = session.post
    with pytest.raises(CosaPayloadError):
        asyncio.run(api.async_list_endpoints())


def test_list_endpoints_rejects_malformed_device_identity():
    api, session = client({"ok": 1, "endpoints": [{"id": "", "name": "Unknown"}]})
    session.get = session.post
    with pytest.raises(CosaPayloadError):
        asyncio.run(api.async_list_endpoints())


def test_list_endpoints_propagates_confirmed_auth_failure():
    api, session = client({"ok": 0}, status=401)
    session.get = session.post
    with pytest.raises(CosaAuthError):
        asyncio.run(api.async_list_endpoints())



def test_control_write_hard_disabled_by_default():
    api, session = client({"ok": 1})
    with pytest.raises(RuntimeError, match="disabled"):
        asyncio.run(api.async_control_command(DEVICE, option="frozen"))
    assert session.calls == []


def test_control_command_uses_exact_vendor_path_and_semantic_ack():
    session = FakeSession({"ok": 1})
    api = CosaApiClient(session=session, base_url="https://kiwi.cosa.com.tr",
                        token="unit-only", allow_physical_writes=True)
    assert asyncio.run(api.async_control_command(DEVICE, option="frozen")) == {"ok": 1}
    assert session.calls[-1][0].endswith("/api/endpoints/setOption")
    assert session.calls[-1][1]["json"] == {"endpoint": DEVICE, "option": "frozen"}


def test_vendor_http_200_rejection_fails_command():
    session = FakeSession({"ok": 0, "error": "not accepted"})
    api = CosaApiClient(session=session, base_url="https://kiwi.cosa.com.tr",
                        token="unit-only", allow_physical_writes=True)
    with pytest.raises(CosaRejectedError):
        asyncio.run(api.async_control_command(DEVICE, mode="auto"))


def test_manual_target_temperatures_require_complete_profile_before_write():
    payload = good_endpoint()
    payload.update({"awayTemperature": 16, "sleepTemperature": 18, "customTemperature": 24})
    api, session = client({"ok": 1, "endpoint": payload})
    result = asyncio.run(api.async_control_temperatures(DEVICE))
    assert result == {"home": 22, "away": 16, "sleep": 18, "custom": 24}
    assert len(session.calls) == 1

    payload.pop("customTemperature")
    api, _ = client({"ok": 1, "endpoint": payload})
    with pytest.raises(CosaPayloadError, match="preset"):
        asyncio.run(api.async_control_temperatures(DEVICE))


def test_invalid_vendor_control_payload_cannot_reach_network():
    session = FakeSession({"ok": 1})
    api = CosaApiClient(session=session, base_url="https://kiwi.cosa.com.tr",
                        token="unit-only", allow_physical_writes=True)
    for params in ({"mode": "undocumented"}, {"option": "undocumented"},
                   {"target_temperatures": {"home": 21}},
                   {"mode": "auto", "option": "frozen"}):
        with pytest.raises(ValueError):
            asyncio.run(api.async_control_command(DEVICE, **params))
    assert session.calls == []
