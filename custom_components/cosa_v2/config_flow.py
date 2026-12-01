"""Read-only Cosa V2 setup flow; credentials never appear in logs."""
from __future__ import annotations

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.const import CONF_DEVICE_ID, CONF_EMAIL, CONF_PASSWORD
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import (
    CosaApiClient,
    CosaAuthError,
    CosaPayloadError,
    CosaRejectedError,
    CosaTransientError,
)
from .const import API_BASE_URL, DOMAIN


class CosaV2ConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Configure a specific verified endpoint from the Cosa account."""

    VERSION = 1

    def __init__(self) -> None:
        self._auth_token: str | None = None
        self._email: str | None = None
        self._devices: dict[str, str] = {}

    async def async_step_user(self, user_input: dict | None = None):
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                self._email = user_input[CONF_EMAIL]
                api = CosaApiClient(
                    session=async_get_clientsession(self.hass),
                    base_url=API_BASE_URL,
                    token="",
                )
                self._auth_token = await api.async_login(
                    self._email, user_input[CONF_PASSWORD]
                )
                authorized_api = CosaApiClient(
                    session=async_get_clientsession(self.hass),
                    base_url=API_BASE_URL,
                    token=self._auth_token,
                )
                self._devices = dict(await authorized_api.async_list_endpoints())
                if self._devices:
                    return await self.async_step_select_device()
                errors["base"] = "no_devices"
            except CosaAuthError:
                errors["base"] = "invalid_auth"
            except CosaTransientError:
                errors["base"] = "cannot_connect"
            except (CosaPayloadError, CosaRejectedError):
                errors["base"] = "unknown"

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {vol.Required(CONF_EMAIL): str, vol.Required(CONF_PASSWORD): str}
            ),
            errors=errors,
        )

    async def async_step_select_device(self, user_input: dict | None = None):
        errors: dict[str, str] = {}
        if user_input is not None:
            device_id = user_input.get(CONF_DEVICE_ID)
            if device_id in self._devices:
                await self.async_set_unique_id(device_id)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=f"Cosa V2 - {self._devices[device_id]}",
                    data={
                        CONF_EMAIL: self._email,
                        CONF_DEVICE_ID: device_id,
                        "device_name": self._devices[device_id],
                        "auth_token": self._auth_token,
                    },
                )
            errors["base"] = "invalid_device"
        return self.async_show_form(
            step_id="select_device",
            data_schema=vol.Schema(
                {vol.Required(CONF_DEVICE_ID): vol.In(self._devices)}
            ),
            errors=errors,
        )

    async def async_step_reauth(self, entry_data: dict):
        """Start a vendor-token reauthentication flow."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict | None = None):
        """Renew an expired Cosa token without changing the selected device."""
        errors: dict[str, str] = {}
        if user_input is not None:
            entry = self._get_reauth_entry()
            try:
                api = CosaApiClient(
                    session=async_get_clientsession(self.hass),
                    base_url=API_BASE_URL,
                    token="",
                )
                token = await api.async_login(
                    entry.data[CONF_EMAIL], user_input[CONF_PASSWORD]
                )
                return self.async_update_reload_and_abort(
                    entry, data_updates={"auth_token": token}
                )
            except CosaAuthError:
                errors["base"] = "invalid_auth"
            except CosaTransientError:
                errors["base"] = "cannot_connect"
            except (CosaPayloadError, CosaRejectedError):
                errors["base"] = "unknown"

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({vol.Required(CONF_PASSWORD): str}),
            errors=errors,
        )
