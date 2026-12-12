"""Config flow: sign in on Xiaomi's page (Google supported), pick the vacuum."""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.data_entry_flow import UnknownFlow
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.selector import (
    QrCodeSelector,
    QrCodeSelectorConfig,
    QrErrorCorrectionLevel,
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
        # Xiaomi "long polling" sign-in: Xiaomi's sign-in page (Google, Apple,
        # Facebook or password) on a link/QR code, confirmed in the background.
        self._login_cloud: XiaomiCloud | None = None
        self._login_info: dict[str, Any] | None = None
        self._login_task: asyncio.Task | None = None
        self._login_error: str | None = None

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return S10OptionsFlow()

    @callback
    def async_remove(self) -> None:
        """The flow was closed: stop waiting for a sign-in."""
        self._cancel_login()

    def _new_cloud(self) -> XiaomiCloud:
        session = XiaomiSession()
        if self.source == "reauth":
            session.device_id = self._get_reauth_entry().data.get(
                CONF_DEVICE_ID, session.device_id)
        return XiaomiCloud(async_create_clientsession(self.hass), session, self._country)

    # Step 1: choose the server region -------------------------------------
    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            self._country = user_input[CONF_COUNTRY]
            return await self.async_step_login_method()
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

    # Step 2: choose how to sign in ------------------------------------------
    async def async_step_login_method(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        self._cancel_login()
        return self.async_show_menu(
            step_id="login_method",
            menu_options=["google_login", "qr_login", "browser_login"],
        )

    # -- background sign-in -------------------------------------------------
    def _cancel_login(self) -> None:
        if self._login_task and not self._login_task.done():
            self._login_task.cancel()
        self._login_task = None
        self._login_info = None
        self._login_cloud = None
        self._login_error = None

    async def _async_start_login(self, resume_flow: bool) -> None:
        """Get a fresh sign-in link from Xiaomi and wait for it in the background."""
        self._cancel_login()
        cloud = self._new_cloud()
        info = await cloud.async_start_qr_login()  # raises XiaomiCloudError
        self._login_cloud, self._login_info = cloud, info
        self._login_task = self.hass.async_create_background_task(
            self._async_wait_login(cloud, info, resume_flow), f"{DOMAIN} sign-in"
        )

    async def _async_wait_login(self, cloud: XiaomiCloud, info: dict[str, Any],
                                resume_flow: bool) -> None:
        try:
            await cloud.async_wait_qr_login(info["lp"], float(info.get("timeout") or 300))
            self._login_error = None
        except asyncio.CancelledError:
            raise
        except XiaomiCloudError as err:
            _LOGGER.info("Xiaomi sign-in did not complete: %s", err)
            self._login_error = str(err)
        if resume_flow:
            try:
                await self.hass.config_entries.flow.async_configure(
                    flow_id=self.flow_id, user_input={}
                )
            except UnknownFlow:
                pass

    # Step 2a: Xiaomi's sign-in page in a new window ("Sign in with Google") ---
    async def async_step_google_login(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if self._login_task is None:
            try:
                await self._async_start_login(resume_flow=True)
            except XiaomiCloudError as err:
                return self.async_abort(reason="cannot_connect", description_placeholders={"detail": str(err)})
            assert self._login_info is not None
            return self.async_external_step(
                step_id="google_login", url=self._login_info["loginUrl"]
            )
        return self.async_external_step_done(next_step_id="finish_login")

    async def async_step_finish_login(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        cloud = self._login_cloud
        if cloud is None or self._login_error or not cloud.session.valid:
            detail = self._login_error or "The sign-in was not completed."
            self._cancel_login()
            return self.async_abort(reason="login_failed", description_placeholders={"detail": detail})
        return await self._async_after_login(cloud)

    # Step 2b: QR code for a phone (camera app or any QR scanner) -------------
    async def async_step_qr_login(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        task = self._login_task
        if user_input is not None and task is not None:
            if not task.done():
                try:
                    await asyncio.wait_for(asyncio.shield(task), timeout=20)
                except TimeoutError:
                    errors["base"] = "qr_not_confirmed"
            if task.done():
                if self._login_error or self._login_cloud is None:
                    errors["base"] = "qr_expired"
                    self._cancel_login()
                else:
                    return await self._async_after_login(self._login_cloud)
        elif task is not None and task.done() and self._login_error:
            errors["base"] = "qr_expired"
            self._cancel_login()

        if self._login_task is None:
            try:
                await self._async_start_login(resume_flow=False)
            except XiaomiCloudError as err:
                return self.async_abort(reason="cannot_connect", description_placeholders={"detail": str(err)})
        assert self._login_info is not None
        login_url = self._login_info["loginUrl"]
        return self.async_show_form(
            step_id="qr_login",
            data_schema=vol.Schema({
                vol.Optional("qr_code"): QrCodeSelector(
                    QrCodeSelectorConfig(
                        data=login_url, scale=5,
                        error_correction_level=QrErrorCorrectionLevel.LOW,
                    )
                ),
            }),
            errors=errors,
            description_placeholders={"login_url": login_url},
        )

    # Step 2c (advanced): paste the session text from the browser ------------
    async def async_step_browser_login(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        placeholders = {"login_url": BROWSER_LOGIN_URL, "session_url": BROWSER_SESSION_URL,
                        "detail": ""}
        if user_input is not None:
            cloud = self._new_cloud()
            try:
                await cloud.async_login_from_browser_json(user_input[CONF_SESSION_JSON])
            except XiaomiAuthError as err:
                _LOGGER.info("Xiaomi sign-in failed: %s", err)
                errors["base"] = "invalid_session"
                placeholders["detail"] = str(err)
            except XiaomiCloudError as err:
                _LOGGER.warning("Xiaomi cloud error: %s", err)
                errors["base"] = "cannot_connect"
                placeholders["detail"] = str(err)
            else:
                return await self._async_after_login(cloud)
        return self.async_show_form(
            step_id="browser_login",
            data_schema=vol.Schema({
                vol.Required(CONF_SESSION_JSON): TextSelector(TextSelectorConfig(multiline=True)),
            }),
            errors=errors,
            description_placeholders=placeholders,
        )

    async def _async_after_login(self, cloud: XiaomiCloud) -> ConfigFlowResult:
        """Signed in: finish reauth, or list devices and continue."""
        if self.source == "reauth":
            entry = self._get_reauth_entry()
            return self.async_update_reload_and_abort(
                entry, data={**entry.data, **_session_data(cloud.session)})
        try:
            devices = await cloud.async_get_devices()
        except XiaomiCloudError as err:
            _LOGGER.warning("Signed in, but listing devices failed: %s", err)
            return self.async_abort(reason="device_list_failed",
                                    description_placeholders={"detail": str(err)})
        self._cloud = cloud
        self._devices = [
            d for d in devices if str(d.get("model", "")).startswith(MODEL_PREFIXES)
        ] or devices
        if not self._devices:
            return self.async_abort(reason="no_devices")
        return await self.async_step_device()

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
        return await self.async_step_login_method()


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
