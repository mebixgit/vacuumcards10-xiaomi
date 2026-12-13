"""Config flow tests inside a real Home Assistant (pytest-homeassistant-custom-component).

Run:  pip install pytest-homeassistant-custom-component  &&  pytest tests
The Xiaomi cloud is mocked; everything else is real Home Assistant.
"""
from __future__ import annotations

import asyncio
from unittest.mock import patch

import pytest

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from custom_components.xiaomi_s10_vacuum.const import CONF_DID, DOMAIN
from custom_components.xiaomi_s10_vacuum.xiaomi_cloud import XiaomiAuthError, XiaomiCloud

LOGIN_INFO = {
    "qr": "https://account.xiaomi.com/pass/qr/login?ticket=x",
    "loginUrl": "https://eu.account.xiaomi.com/longPolling/login?ticket=lp_test",
    "lp": "https://eu.lp.account.xiaomi.com/lp/s?k=lp_test",
    "timeout": 300,
}
DEVICES = [
    {"did": "111", "name": "Lamp", "model": "yeelink.light.x"},
    {"did": "222", "name": "Robot", "model": "dreame.vacuum.r2211o", "mac": "AA:BB"},
]


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


@pytest.fixture(autouse=True)
def no_setup(hass: HomeAssistant):
    """Don't set up the integration itself (frontend/http) in these tests."""
    hass.config.components.update({"http", "frontend", "panel_custom"})
    with patch(f"custom_components.{DOMAIN}.async_setup", return_value=True), patch(
        f"custom_components.{DOMAIN}.async_setup_entry", return_value=True
    ):
        yield


def _cloud_mocks(wait_result: str = "ok", wait_delay: float = 0.05):
    async def start(self):
        return dict(LOGIN_INFO)

    async def wait(self, lp_url, timeout=300):
        assert lp_url == LOGIN_INFO["lp"]
        await asyncio.sleep(wait_delay)
        if wait_result != "ok":
            raise XiaomiAuthError("The sign-in link expired before the sign-in was finished")
        self.session.user_id = "42"
        self.session.service_token = "TOKEN"
        self.session.ssecurity = "c2VjdXJpdHk="
        self.session.pass_token = "PT"

    async def devices(self):
        return list(DEVICES)

    return (
        patch.object(XiaomiCloud, "async_start_qr_login", start),
        patch.object(XiaomiCloud, "async_wait_qr_login", wait),
        patch.object(XiaomiCloud, "async_get_devices", devices),
    )


async def _to_menu(hass: HomeAssistant):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "user"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"country": "de"})
    assert result["type"] is FlowResultType.MENU
    assert result["menu_options"] == ["google_login", "qr_login", "browser_login"]
    return result


async def test_google_sign_in_on_xiaomi_page(hass: HomeAssistant) -> None:
    m1, m2, m3 = _cloud_mocks()
    with m1, m2, m3:
        result = await _to_menu(hass)
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"next_step_id": "google_login"}
        )
        assert result["type"] is FlowResultType.EXTERNAL_STEP
        assert result["url"] == LOGIN_INFO["loginUrl"]
        flow_id = result["flow_id"]

        # The background waiter resumes the flow by itself once signed in.
        await asyncio.sleep(0.2)
        await hass.async_block_till_done()
        result = await hass.config_entries.flow.async_configure(flow_id)
        assert result["type"] is FlowResultType.FORM and result["step_id"] == "device"
        # Only vacuums are offered
        options = result["data_schema"].schema[CONF_DID].config["options"]
        assert [o["value"] for o in options] == ["222"]

        result = await hass.config_entries.flow.async_configure(flow_id, {CONF_DID: "222"})
        assert result["type"] is FlowResultType.CREATE_ENTRY
        assert result["data"]["service_token"] == "TOKEN"
        assert result["data"]["pass_token"] == "PT"
        assert result["data"]["model"] == "dreame.vacuum.r2211o"


async def test_google_sign_in_expired(hass: HomeAssistant) -> None:
    m1, m2, m3 = _cloud_mocks(wait_result="expired")
    with m1, m2, m3:
        result = await _to_menu(hass)
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"next_step_id": "google_login"}
        )
        flow_id = result["flow_id"]
        await asyncio.sleep(0.2)
        await hass.async_block_till_done()
        result = await hass.config_entries.flow.async_configure(flow_id)
        assert result["type"] is FlowResultType.ABORT
        assert result["reason"] == "login_failed"
        assert "expired" in result["description_placeholders"]["detail"]


async def test_qr_code_with_phone(hass: HomeAssistant) -> None:
    m1, m2, m3 = _cloud_mocks()
    with m1, m2, m3:
        result = await _to_menu(hass)
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"next_step_id": "qr_login"}
        )
        assert result["type"] is FlowResultType.FORM and result["step_id"] == "qr_login"
        qr = result["data_schema"].schema["qr_code"]
        assert qr.config["data"] == LOGIN_INFO["loginUrl"]
        assert result["description_placeholders"]["login_url"] == LOGIN_INFO["loginUrl"]

        result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
        assert result["type"] is FlowResultType.FORM and result["step_id"] == "device"


async def test_qr_code_not_confirmed_yet(hass: HomeAssistant) -> None:
    m1, m2, m3 = _cloud_mocks(wait_delay=60)
    with m1, m2, m3, patch(
        "custom_components.xiaomi_s10_vacuum.config_flow.asyncio.wait_for",
        side_effect=TimeoutError,
    ):
        result = await _to_menu(hass)
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"next_step_id": "qr_login"}
        )
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
        assert result["type"] is FlowResultType.FORM
        assert result["errors"] == {"base": "qr_not_confirmed"}
        # Closing the dialog stops the background wait
        hass.config_entries.flow.async_abort(result["flow_id"])
        await hass.async_block_till_done()
