"""Home Assistant config flow contracts; run using the HA runtime test environment."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

pytest.importorskip("homeassistant")

from custom_components.cosa_v2.api import CosaAuthError, CosaTransientError


def flow_with_api(monkeypatch, *, login_error=None, list_error=None, endpoints=None):
    from custom_components.cosa_v2 import config_flow

    class FakeClient:
        def __init__(self, session, base_url, token):
            self.token = token

        async def async_login(self, email, password):
            if login_error:
                raise login_error
            return "fake-issued-token"

        async def async_list_endpoints(self):
            if list_error:
                raise list_error
            return endpoints if endpoints is not None else [("sample-1", "Salon")]

    monkeypatch.setattr(config_flow, "CosaApiClient", FakeClient)
    monkeypatch.setattr(config_flow, "async_get_clientsession", lambda hass: object())
    flow = config_flow.CosaV2ConfigFlow()
    flow.hass = SimpleNamespace()
    flow.async_set_unique_id = AsyncMock(return_value=None)
    flow._abort_if_unique_id_configured = lambda: None
    return flow


def test_valid_login_displays_device_selection(monkeypatch):
    flow = flow_with_api(monkeypatch)
    result = asyncio.run(flow.async_step_user({"email": "user@example.invalid", "password": "fake-secret"}))
    assert result["type"] == "form"
    assert result["step_id"] == "select_device"
    assert "fake-secret" not in repr(result)


def test_device_selection_creates_unique_entry(monkeypatch):
    flow = flow_with_api(monkeypatch)
    asyncio.run(flow.async_step_user({"email": "user@example.invalid", "password": "fake-secret"}))
    result = asyncio.run(flow.async_step_select_device({"device_id": "sample-1"}))
    assert result["type"] == "create_entry"
    assert result["data"]["device_id"] == "sample-1"
    assert result["data"]["auth_token"] == "fake-issued-token"
    flow.async_set_unique_id.assert_awaited_once_with("sample-1")


def test_invalid_login_shows_safe_error(monkeypatch):
    flow = flow_with_api(monkeypatch, login_error=CosaAuthError("secret in upstream error"))
    result = asyncio.run(flow.async_step_user({"email": "user@example.invalid", "password": "fake-secret"}))
    assert result["errors"] == {"base": "invalid_auth"}
    assert "secret" not in repr(result)


def test_transient_login_error_does_not_reauth(monkeypatch):
    flow = flow_with_api(monkeypatch, login_error=CosaTransientError("cloud outage"))
    result = asyncio.run(flow.async_step_user({"email": "user@example.invalid", "password": "fake-secret"}))
    assert result["errors"] == {"base": "cannot_connect"}


def test_no_devices_shows_form_error(monkeypatch):
    flow = flow_with_api(monkeypatch, endpoints=[])
    result = asyncio.run(flow.async_step_user({"email": "user@example.invalid", "password": "fake-secret"}))
    assert result["errors"] == {"base": "no_devices"}


def test_invalid_selection_is_rejected(monkeypatch):
    flow = flow_with_api(monkeypatch)
    asyncio.run(flow.async_step_user({"email": "user@example.invalid", "password": "fake-secret"}))
    result = asyncio.run(flow.async_step_select_device({"device_id": "not-account-device"}))
    assert result["type"] == "form"
    assert result["errors"] == {"base": "invalid_device"}


def test_duplicate_device_aborts(monkeypatch):
    from homeassistant.data_entry_flow import AbortFlow

    flow = flow_with_api(monkeypatch)
    flow._abort_if_unique_id_configured = lambda: (_ for _ in ()).throw(AbortFlow("already_configured"))
    asyncio.run(flow.async_step_user({"email": "user@example.invalid", "password": "fake-secret"}))
    with pytest.raises(AbortFlow, match="already_configured"):
        asyncio.run(flow.async_step_select_device({"device_id": "sample-1"}))


def test_reauth_updates_only_token_for_existing_entry(monkeypatch):
    flow = flow_with_api(monkeypatch)
    old_entry = SimpleNamespace(data={"email": "user@example.invalid", "device_id": "sample-1", "auth_token": "expired"})
    flow._get_reauth_entry = lambda: old_entry
    captured = {}
    def update(entry, **kwargs):
        captured.update(kwargs)
        return {"type": "abort", "reason": "reauth_successful"}
    flow.async_update_reload_and_abort = update
    result = asyncio.run(flow.async_step_reauth_confirm({"password": "fake-secret"}))
    assert result["reason"] == "reauth_successful"
    assert captured["data_updates"]["auth_token"] == "fake-issued-token"
    assert "password" not in repr(captured)


def test_reauth_transient_failure_keeps_entry(monkeypatch):
    flow = flow_with_api(monkeypatch, login_error=CosaTransientError("timeout"))
    flow._get_reauth_entry = lambda: SimpleNamespace(data={"email": "user@example.invalid", "device_id": "sample-1"})
    result = asyncio.run(flow.async_step_reauth_confirm({"password": "fake-secret"}))
    assert result["errors"] == {"base": "cannot_connect"}


def test_reauth_bad_password_reports_invalid_auth(monkeypatch):
    flow = flow_with_api(monkeypatch, login_error=CosaAuthError("invalid"))
    flow._get_reauth_entry = lambda: SimpleNamespace(data={"email": "user@example.invalid", "device_id": "sample-1"})
    result = asyncio.run(flow.async_step_reauth_confirm({"password": "fake-secret"}))
    assert result["errors"] == {"base": "invalid_auth"}
