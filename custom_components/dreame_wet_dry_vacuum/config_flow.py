"""Config flow for Dreame wet & dry vacuum."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    CountrySelector,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import DreameAPI, DreameAPIError, DreameAuthError
from .const import (
    CONF_COUNTRY,
    CONF_DEVICE_ID,
    CONF_PROFILE,
    CONF_REGION,
    DOMAIN,
    LEGACY_COUNTRY,
    PROFILE_SCHEMA_KEY,
    REGIONS,
    WET_DRY_MODEL_PREFIX,
)
from .models import PROFILE_AUTO, PROFILES_BY_KEY

_PROFILE_OPTIONS = [PROFILE_AUTO, *PROFILES_BY_KEY]
# Hides the password while it is typed.
_PASSWORD_SELECTOR = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))


def _user_schema(default_country: str | None) -> vol.Schema:
    """Use HA's country silently; ask only when the system has no country."""
    fields = {
        vol.Required(CONF_USERNAME): str,
        vol.Required(CONF_PASSWORD): _PASSWORD_SELECTOR,
        vol.Required(CONF_REGION, default="auto"): vol.In(REGIONS),
    }
    if not default_country:
        fields[vol.Required(CONF_COUNTRY)] = CountrySelector()
    return vol.Schema(fields)


def _reconfigure_schema(values: Mapping[str, Any], default_country: str) -> vol.Schema:
    """Show the current connection; the password is never sent to the browser."""
    region = values.get(CONF_REGION, "auto")
    country = str(values.get(CONF_COUNTRY) or "").upper()
    return vol.Schema(
        {
            vol.Required(CONF_USERNAME, default=values[CONF_USERNAME]): str,
            vol.Required(CONF_PASSWORD): _PASSWORD_SELECTOR,
            # A device may be saved with a server that no longer exists.
            vol.Required(
                CONF_REGION, default=region if region in REGIONS else "auto"
            ): vol.In(REGIONS),
            vol.Required(
                CONF_COUNTRY, default=country if len(country) == 2 else default_country
            ): CountrySelector(),
        }
    )


STEP_REAUTH_SCHEMA = vol.Schema({vol.Required(CONF_PASSWORD): _PASSWORD_SELECTOR})


def _is_wet_dry(device: dict[str, Any]) -> bool:
    """Return whether a device-list record is a wet & dry stick vacuum."""
    model = str(device.get("model") or "").strip().lower()
    return model.startswith(WET_DRY_MODEL_PREFIX)


def _device_name(device: dict[str, Any]) -> str:
    """Best available display name for a device-list record."""
    return (
        (device.get("deviceInfo") or {}).get("displayName")
        or device.get("customName")
        or device.get("model")
        or str(device.get("did"))
    )


class DreameWetDryConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle the config flow for Dreame wet & dry vacuum."""

    VERSION = 1

    def __init__(self) -> None:
        self._username: str = ""
        self._password: str = ""
        self._region: str = "auto"
        self._country: str = ""
        self._devices: list[dict[str, Any]] = []

    def _api(
        self, username: str, password: str, region: str, country: str
    ) -> DreameAPI:
        return DreameAPI(
            username,
            password,
            region,
            country=country,
            session=async_get_clientsession(self.hass),
        )

    async def async_step_user(self, user_input=None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        country = (self.hass.config.country or "").upper()
        if len(country) != 2:
            country = ""

        if user_input is not None:
            self._username = user_input[CONF_USERNAME].strip()
            self._password = user_input[CONF_PASSWORD]
            self._region = user_input[CONF_REGION]
            self._country = (user_input.get(CONF_COUNTRY) or country).upper()

            api = self._api(
                self._username, self._password, self._region, self._country
            )
            try:
                await api.login()
                self._devices = [
                    device for device in await api.get_devices() if _is_wet_dry(device)
                ]
            except DreameAuthError:
                errors["base"] = "invalid_auth"
            except DreameAPIError:
                errors["base"] = "cannot_connect"

            if not errors:
                if len(self._devices) == 1:
                    return await self._async_create_entry(self._devices[0])
                if len(self._devices) > 1:
                    return await self.async_step_device()
                errors["base"] = "no_devices"

        return self.async_show_form(
            step_id="user",
            data_schema=_user_schema(country or None),
            errors=errors,
        )

    async def async_step_device(self, user_input=None) -> ConfigFlowResult:
        if user_input is not None:
            device = next(
                (d for d in self._devices if str(d["did"]) == str(user_input[CONF_DEVICE_ID])),
                None,
            )
            if device:
                return await self._async_create_entry(device)

        device_options = {
            str(d["did"]): f"{_device_name(d)} ({d.get('model', 'unknown')})"
            for d in self._devices
        }

        return self.async_show_form(
            step_id="device",
            data_schema=vol.Schema(
                {vol.Required(CONF_DEVICE_ID): vol.In(device_options)}
            ),
        )

    async def _async_create_entry(self, device: dict[str, Any]) -> ConfigFlowResult:
        raw_device_id = device["did"]
        device_id = str(raw_device_id)
        await self.async_set_unique_id(device_id)
        self._abort_if_unique_id_configured()
        # Entries created before unique_id was set are only matchable by data
        self._async_abort_entries_match({CONF_DEVICE_ID: raw_device_id})
        if raw_device_id != device_id:
            self._async_abort_entries_match({CONF_DEVICE_ID: device_id})

        name = _device_name(device)
        return self.async_create_entry(
            title=name,
            data={
                CONF_USERNAME: self._username,
                CONF_PASSWORD: self._password,
                CONF_REGION: self._region,
                CONF_COUNTRY: self._country,
                CONF_DEVICE_ID: device_id,
                "device_model": device.get("model", ""),
                "device_name": name,
                PROFILE_SCHEMA_KEY: 1,
            },
        )

    async def async_step_reauth(self, entry_data: dict[str, Any]) -> ConfigFlowResult:
        """Handle re-authentication after the stored password stopped working."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input=None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        entry = self._get_reauth_entry()

        if user_input is not None:
            username = entry.data[CONF_USERNAME].strip()
            api = self._api(
                username,
                user_input[CONF_PASSWORD],
                entry.data.get(CONF_REGION, "auto"),
                entry.data.get(CONF_COUNTRY)
                or (self.hass.config.country or "").upper()
                or LEGACY_COUNTRY,
            )
            try:
                await api.login()
            except DreameAuthError:
                errors["base"] = "invalid_auth"
            except DreameAPIError:
                errors["base"] = "cannot_connect"

            if not errors:
                updates = {CONF_PASSWORD: user_input[CONF_PASSWORD]}
                if username != entry.data[CONF_USERNAME]:
                    updates[CONF_USERNAME] = username
                return self._async_save_and_reload(
                    entry, updates, "reauth_successful"
                )

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=STEP_REAUTH_SCHEMA,
            description_placeholders={"username": entry.data[CONF_USERNAME]},
            errors=errors,
        )

    async def async_step_reconfigure(self, user_input=None) -> ConfigFlowResult:
        """Change the account or the server of a vacuum, and keep its entities."""
        errors: dict[str, str] = {}
        entry = self._get_reconfigure_entry()

        if user_input is not None:
            updates = {
                CONF_USERNAME: user_input[CONF_USERNAME].strip(),
                CONF_PASSWORD: user_input[CONF_PASSWORD],
                CONF_REGION: user_input[CONF_REGION],
                CONF_COUNTRY: user_input[CONF_COUNTRY].upper(),
            }
            api = self._api(
                updates[CONF_USERNAME],
                updates[CONF_PASSWORD],
                updates[CONF_REGION],
                updates[CONF_COUNTRY],
            )
            devices = None
            try:
                await api.login()
                devices = await api.get_devices()
                # Same check as at startup: saved only if the vacuum will load.
                await api.get_device_record(entry.data[CONF_DEVICE_ID], devices)
            except DreameAuthError:
                errors["base"] = "invalid_auth"
            except DreameAPIError:
                errors["base"] = (
                    "cannot_connect" if devices is None else "device_not_found"
                )

            if not errors:
                return self._async_save_and_reload(
                    entry, updates, "reconfigure_successful"
                )

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=_reconfigure_schema(
                user_input or entry.data,
                (self.hass.config.country or LEGACY_COUNTRY).upper(),
            ),
            errors=errors,
        )

    @callback
    def _async_save_and_reload(
        self, entry: ConfigEntry, updates: dict[str, Any], reason: str
    ) -> ConfigFlowResult:
        """Save the connection, load the vacuum again and end the flow.

        Not async_update_reload_and_abort: Home Assistant reports it as a mistake
        for an integration with an update listener. Ours leaves this reload to us.
        """
        self.hass.config_entries.async_update_entry(
            entry, data={**entry.data, **updates}
        )
        self.hass.config_entries.async_schedule_reload(entry.entry_id)
        return self.async_abort(reason=reason)

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: ConfigEntry,
    ) -> DreameWetDryOptionsFlow:
        """Return the options flow handler."""
        return DreameWetDryOptionsFlow()


class DreameWetDryOptionsFlow(OptionsFlow):
    """Handle options for an existing Dreame wet & dry vacuum entry."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Let the user choose or override the device profile."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)

        current = self.config_entry.options.get(CONF_PROFILE, PROFILE_AUTO)
        if current not in _PROFILE_OPTIONS:
            current = PROFILE_AUTO

        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_PROFILE, default=current): SelectSelector(
                        SelectSelectorConfig(
                            options=_PROFILE_OPTIONS,
                            mode=SelectSelectorMode.DROPDOWN,
                            translation_key="profile",
                        )
                    )
                }
            ),
        )
