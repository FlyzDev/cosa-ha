"""Cosa cloud client; physical writes require a separate explicit hard gate."""
from __future__ import annotations

import asyncio
import json
import math
import time
from collections.abc import Mapping
from typing import Any

from aiohttp import ClientError, ClientSession

from .models import EndpointSnapshot

API_GET_ENDPOINT = "/api/endpoints/getEndpoint"
API_LOGIN = "/api/users/login"
API_GET_ENDPOINTS = "/api/endpoints/getEndpoints/"
API_SET_MODE = "/api/endpoints/setMode"
API_SET_OPTION = "/api/endpoints/setOption"
API_SET_TARGET_TEMPERATURES = "/api/endpoints/setTargetTemperatures"
AUTH_CODES = {104, 105}


class CosaTransientError(Exception):
    """Retryable cloud or network failure."""


class CosaAuthError(Exception):
    """Invalid or expired authentication."""


class CosaPayloadError(Exception):
    """Unusable or mismatched device payload."""


class CosaRejectedError(Exception):
    """API explicitly declined the request."""


def _number(value: Any, name: str, *, required: bool = False) -> float | None:
    if value is None and not required:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise CosaPayloadError(f"Invalid {name} type")
    parsed = float(value)
    if not math.isfinite(parsed):
        raise CosaPayloadError(f"Invalid {name} value")
    return parsed


def parse_endpoint(payload: object, endpoint_id: str) -> EndpointSnapshot:
    """Normalize only fields demonstrated by observed read-only API responses."""
    if not isinstance(payload, dict):
        raise CosaPayloadError("Endpoint response is not a JSON object")
    endpoint = payload.get("endpoint")
    if not isinstance(endpoint, dict):
        raise CosaPayloadError("Missing endpoint object")
    if endpoint.get("id") != endpoint_id:
        raise CosaPayloadError("Endpoint identity mismatch")

    option = endpoint.get("option")
    if option is not None and not isinstance(option, str):
        raise CosaPayloadError("Invalid option type")
    target_field = {
        "home": "homeTemperature",
        "away": "awayTemperature",
        "sleep": "sleepTemperature",
        "custom": "customTemperature",
    }.get(option)
    target = _number(endpoint.get(target_field), target_field) if target_field else None
    for field in ("mode", "combiState"):
        if endpoint.get(field) is not None and not isinstance(endpoint[field], str):
            raise CosaPayloadError(f"Invalid {field} type")
    return EndpointSnapshot(
        device_id=endpoint_id,
        room_temperature=_number(endpoint.get("temperature"), "temperature", required=True),
        target_temperature=target,
        humidity=_number(endpoint.get("humidity"), "humidity"),
        mode=endpoint.get("mode"),
        option=option,
        combi_state=endpoint.get("combiState"),
        received_at=time.monotonic(),
    )


class CosaApiClient:
    """Thin client; never logs or reveals credential-bearing payloads."""

    def __init__(
        self, session: ClientSession, base_url: str, token: str, *, allow_physical_writes: bool = False
    ) -> None:
        self._session = session
        self._base_url = base_url.rstrip("/")
        self._token = token
        self._allow_physical_writes = allow_physical_writes

    async def _request(self, path: str, body: dict, *, authenticated: bool, method: str = "POST") -> dict:
        headers = {"authToken": self._token} if authenticated else {}
        try:
            async with (self._session.get(self._base_url + path, headers=headers) if method == "GET" else self._session.post(self._base_url + path, json=body, headers=headers)) as response:
                if response.status in (401, 403):
                    raise CosaAuthError("Cosa rejected authentication")
                if response.status == 429 or response.status >= 500:
                    raise CosaTransientError("Cosa cloud temporarily unavailable")
                if response.status != 200:
                    raise CosaRejectedError("Cosa cloud rejected request")
                try:
                    data = await response.json()
                except (ValueError, json.JSONDecodeError) as exc:
                    raise CosaPayloadError("Invalid Cosa JSON") from exc
        except (TimeoutError, asyncio.TimeoutError, ClientError) as exc:
            raise CosaTransientError("Cosa cloud connection failed") from exc

        if not isinstance(data, dict):
            raise CosaPayloadError("Invalid Cosa response object")
        if data.get("ok") != 1:
            code = data.get("errorCode", data.get("code"))
            if code in AUTH_CODES:
                raise CosaAuthError("Cosa session expired")
            raise CosaRejectedError("Cosa application rejected request")
        return data

    async def async_list_endpoints(self) -> list[tuple[str, str]]:
        """Return verified (id, display name) pairs for user-owned devices."""
        payload = await self._request(API_GET_ENDPOINTS, {}, authenticated=True, method="GET")
        endpoints = payload.get("endpoints")
        if not isinstance(endpoints, list):
            raise CosaPayloadError("Missing endpoint list")
        choices: list[tuple[str, str]] = []
        seen: set[str] = set()
        for endpoint in endpoints:
            if not isinstance(endpoint, dict):
                raise CosaPayloadError("Invalid endpoint listing")
            device_id = endpoint.get("id")
            name = endpoint.get("name")
            if not isinstance(device_id, str) or not device_id or (name is not None and not isinstance(name, str)):
                raise CosaPayloadError("Invalid endpoint listing")
            if device_id in seen:
                raise CosaPayloadError("Duplicate endpoint identity")
            seen.add(device_id)
            choices.append((device_id, name or device_id))
        return choices

    async def async_get_endpoint(self, endpoint_id: str) -> EndpointSnapshot:
        payload = await self._request(API_GET_ENDPOINT, {"endpoint": endpoint_id}, authenticated=True)
        return parse_endpoint(payload, endpoint_id)

    async def async_control_temperatures(self, endpoint_id: str) -> dict[str, float]:
        """Read and verify all four preset targets before any manual write."""
        payload = await self._request(API_GET_ENDPOINT, {"endpoint": endpoint_id}, authenticated=True)
        parse_endpoint(payload, endpoint_id)
        endpoint = payload["endpoint"]
        mapping = {
            "home": "homeTemperature",
            "away": "awayTemperature",
            "sleep": "sleepTemperature",
            "custom": "customTemperature",
        }
        values = {}
        for key, field in mapping.items():
            number = endpoint.get(field)
            if (
                not isinstance(number, (int, float))
                or isinstance(number, bool)
                or not math.isfinite(number)
                or not 5 <= number <= 35
            ):
                raise CosaPayloadError("Missing/invalid preset temperature")
            values[key] = float(number)
        return values

    async def async_control_command(
        self, endpoint_id: str, *, mode: str | None = None,
        option: str | None = None,
        target_temperatures: dict[str, float] | None = None
    ) -> dict:
        """Perform exactly one allowlisted write; semantic ok=1 is required."""
        if not self._allow_physical_writes:
            raise RuntimeError("Cosa V2 physical commands disabled")
        if not isinstance(endpoint_id, str) or not endpoint_id:
            raise ValueError("Missing endpoint")
        count = sum(value is not None for value in (mode, option, target_temperatures))
        if count != 1:
            raise ValueError("Exactly one control operation is required")
        if mode is not None:
            if mode not in ("manual", "auto", "schedule"):
                raise ValueError("Unknown Cosa mode")
            return await self._request(
                API_SET_MODE, {"endpoint": endpoint_id, "mode": mode}, authenticated=True
            )
        if option is not None:
            if option not in ("frozen", "home"):
                raise ValueError("Unknown Cosa option")
            return await self._request(
                API_SET_OPTION, {"endpoint": endpoint_id, "option": option}, authenticated=True
            )
        required = {"home", "away", "sleep", "custom"}
        if not isinstance(target_temperatures, dict) or set(target_temperatures) != required:
            raise ValueError("All four target temperatures are required")
        if any(
            not isinstance(v, (int, float)) or isinstance(v, bool)
            or not math.isfinite(v) or not 5 <= v <= 35
            for v in target_temperatures.values()
        ):
            raise ValueError("Invalid preset temperature")
        return await self._request(
            API_SET_TARGET_TEMPERATURES,
            {"endpoint": endpoint_id, "targetTemperatures": target_temperatures},
            authenticated=True,
        )

    async def async_login(self, email: str, password: str) -> str:
        payload = await self._request(API_LOGIN, {"email": email, "password": password}, authenticated=False)
        token = payload.get("authToken")
        if not isinstance(token, str) or not token:
            raise CosaAuthError("Cosa did not issue a token")
        return token
