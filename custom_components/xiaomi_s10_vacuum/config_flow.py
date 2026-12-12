"""Config flow: sign in on Xiaomi's page (Google supported), pick the vacuum."""
from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
)

from .const import (
    BROWSER_LOGIN_URL,
    BROWSER_SESSION_URL,
    CONF_C_USER_ID,
    CONF_COUNTRY,
    CONF_DEVICE_ID,
    CONF_DEVICE_NAME,
    CONF_DID,
    CONF_MAC,
    CONF_MODEL,
    CONF_PASS_TOKEN,
    CONF_SERVICE_TOKEN,
    CONF_SSECURITY,
    CONF_USER_ID,
    DEFAULT_COUNTRY,
    DOMAIN,
    MODEL_PREFIXES,
    SERVERS,
    SUPPORTED_MODELS,
)
from .coordinator import OPT_MAP_AES_IV
from .xiaomi_cloud import XiaomiAuthError, XiaomiCloud, XiaomiCloudError, XiaomiSession

_LOGGER = logging.getLogger(__name__)

CONF_SESSION_JSON = "session_json"


def _session_from(data: Mapping[str, Any]) -> XiaomiSession:
    session = XiaomiSession(
        user_id=str(data.get(CONF_USER_ID, "")),
        c_user_id=str(data.get(CONF_C_USER_ID, "")),
        pass_token=data.get(CONF_PASS_TOKEN, ""),
        service_token=data.get(CONF_SERVICE_TOKEN, ""),
        ssecurity=data.get(CONF_SSECURITY, ""),
    )
    if data.get(CONF_DEVICE_ID):
        session.device_id = data[CONF_DEVICE_ID]
    return session


def _session_data(session: XiaomiSession) -> dict[str, Any]:
    return {
        CONF_USER_ID: session.user_id,
        CONF_C_USER_ID: session.c_user_id,
        CONF_PASS_TOKEN: session.pass_token,
        CONF_SERVICE_TOKEN: session.service_token,
        CONF_SSECURITY: session.ssecurity,
        CONF_DEVICE_ID: session.device_id,
    }


class S10ConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow."""

    VERSION = 1

    def __init__(self) -> None:
        self._country = DEFAULT_COUNTRY
        self._cloud: XiaomiCloud | None = None
        self._devices: list[dict[str, Any]] = []

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return S10OptionsFlow()

    # Step 1: choose the server region -------------------------------------
    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            self._country = user_input[CONF_COUNTRY]
            return await self.async_step_browser_login()
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({
                vol.Required(CONF_COUNTRY, default=DEFAULT_COUNTRY): SelectSelector(
                    SelectSelectorConfig(
                        options=[SelectOptionDict(value=k, label=f"{v} ({k})")
                                 for k, v in SERVERS.items()],
                        mode=SelectSelectorMode.DROPDOWN,
                    )
                ),
            }),
        )

    # Step 2: sign in with Google on Xiaomi's page, paste the session JSON --
    async def async_step_browser_login(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        placeholders = {"login_url": BROWSER_LOGIN_URL, "session_url": BROWSER_SESSION_URL}
        if user_input is not None:
            http = async_create_clientsession(self.hass)
            session = XiaomiSession()
            if self.source == "reauth":
                session.device_id = self._get_reauth_entry().data.get(
                    CONF_DEVICE_ID, session.device_id)
            cloud = XiaomiCloud(http, session, self._country)
            try:
                await cloud.async_login_from_browser_json(user_input[CONF_SESSION_JSON])
                devices = await cloud.async_get_devices()
            except XiaomiAuthError as err:
                _LOGGER.info("Xiaomi sign-in failed: %s", err)
                errors["base"] = "invalid_session"
                placeholders["detail"] = str(err)
            except XiaomiCloudError as err:
                _LOGGER.warning("Xiaomi cloud error: %s", err)
                errors["base"] = "cannot_connect"
                placeholders["detail"] = str(err)
            else:
                self._cloud = cloud
                if self.source == "reauth":
                    entry = self._get_reauth_entry()
                    return self.async_update_reload_and_abort(
                        entry, data={**entry.data, **_session_data(session)})
                self._devices = [
                    d for d in devices if str(d.get("model", "")).startswith(MODEL_PREFIXES)
                ] or devices
                if not self._devices:
                    return self.async_abort(reason="no_devices")
                return await self.async_step_device()
        placeholders.setdefault("detail", "")
        return self.async_show_form(
            step_id="browser_login",
            data_schema=vol.Schema({
                vol.Required(CONF_SESSION_JSON): TextSelector(TextSelectorConfig(multiline=True)),
            }),
            errors=errors,
            description_placeholders=placeholders,
        )

    # Step 3: pick the vacuum -------------------------------------------------
    async def async_step_device(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        assert self._cloud is not None
        if user_input is not None:
            device = next(d for d in self._devices if str(d["did"]) == user_input[CONF_DID])
            await self.async_set_unique_id(str(device["did"]))
            self._abort_if_unique_id_configured()
            return self.async_create_entry(
                title=device.get("name") or "Xiaomi Robot Vacuum S10+",
                data={
                    CONF_COUNTRY: self._country,
                    CONF_DID: str(device["did"]),
                    CONF_MODEL: device.get("model", ""),
                    CONF_MAC: device.get("mac", ""),
                    CONF_DEVICE_NAME: device.get("name", ""),
                    **_session_data(self._cloud.session),
                },
            )

        def label(d: dict[str, Any]) -> str:
            model = d.get("model", "?")
            known = " ✓" if model in SUPPORTED_MODELS else ""
            online = "" if d.get("isOnline", True) else " (offline)"
            return f"{d.get('name', 'Device')} — {model}{known}{online}"

        default = next((str(d["did"]) for d in self._devices
                        if d.get("model") in SUPPORTED_MODELS), str(self._devices[0]["did"]))
        return self.async_show_form(
            step_id="device",
            data_schema=vol.Schema({
                vol.Required(CONF_DID, default=default): SelectSelector(
                    SelectSelectorConfig(
                        options=[SelectOptionDict(value=str(d["did"]), label=label(d))
                                 for d in self._devices],
                        mode=SelectSelectorMode.LIST,
                    )
                ),
            }),
        )

    # Re-authentication ----------------------------------------------------
    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        self._country = entry_data.get(CONF_COUNTRY, DEFAULT_COUNTRY)
        return await self.async_step_browser_login()


class S10OptionsFlow(OptionsFlow):
    """Advanced options."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema({
                vol.Optional(
                    OPT_MAP_AES_IV,
                    description={"suggested_value": self.config_entry.options.get(OPT_MAP_AES_IV, "")},
                ): str,
            }),
        )
