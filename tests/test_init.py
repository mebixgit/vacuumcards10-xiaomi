"""Set up the integration in a real Home Assistant with a mocked Xiaomi cloud."""
from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant

from custom_components.xiaomi_s10_vacuum import const
from custom_components.xiaomi_s10_vacuum.xiaomi_cloud import XiaomiCloud

from .test_offline import EXTRA, _encode, _frame_bytes, _segmented_pixels

PROPS = {
    const.PROP_STATE: 6, const.PROP_ERROR: 0, const.PROP_BATTERY: 87, const.PROP_CHARGING: 1,
    const.PROP_STATUS: 6, const.PROP_CLEANING_TIME: 31, const.PROP_CLEANED_AREA: 23,
    const.PROP_SUCTION: 1, const.PROP_WATER: 2, const.PROP_WATER_TANK: 1,
    const.PROP_TASK_STATUS: 0, const.PROP_CLEANING_MODE: 0,
    const.PROP_MAIN_BRUSH_HOURS: 250, const.PROP_MAIN_BRUSH_LEFT: 82,
    const.PROP_SIDE_BRUSH_HOURS: 120, const.PROP_SIDE_BRUSH_LEFT: 64,
    const.PROP_FILTER_LEFT: 9, const.PROP_FILTER_HOURS: 14,
}
MAP_TEXT = _encode(_frame_bytes(_segmented_pixels(), EXTRA))


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


@pytest.fixture
def entry(hass: HomeAssistant) -> MockConfigEntry:
    hass.config.components.update({"http", "frontend", "panel_custom"})
    hass.http = MagicMock()  # the image platform registers a view
    entry = MockConfigEntry(
        domain=const.DOMAIN,
        unique_id="222",
        title="Robot",
        data={
            "country": "de", "did": "222", "model": "dreame.vacuum.r2211o", "mac": "AA:BB",
            "device_name": "Robot", "user_id": "42", "c_user_id": "c42", "pass_token": "PT",
            "service_token": "TOKEN", "ssecurity": "c2VjdXJpdHk=", "device_id": "abcdefgh",
        },
    )
    entry.add_to_hass(hass)
    return entry


async def test_setup_creates_entities_and_map(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    action = AsyncMock(return_value={"code": 0, "out": [{"piid": 3, "value": "obj/1,"}]})
    with patch(f"custom_components.{const.DOMAIN}.async_setup", return_value=True), \
            patch.object(XiaomiCloud, "async_get_props", AsyncMock(return_value=dict(PROPS))), \
            patch.object(XiaomiCloud, "async_action", action), \
            patch.object(XiaomiCloud, "async_set_prop", AsyncMock(return_value=None)), \
            patch.object(XiaomiCloud, "async_get_file_url", AsyncMock(return_value="https://x/map")), \
            patch.object(XiaomiCloud, "async_download_text", AsyncMock(return_value=MAP_TEXT)):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        assert entry.state is ConfigEntryState.LOADED

        vac = hass.states.get("vacuum.robot")
        assert vac is not None, sorted(hass.states.async_entity_ids())
        assert vac.state == "docked"
        assert vac.attributes["fan_speed"] == "standard"
        assert hass.states.get("sensor.robot_battery").state == "87"
        assert hass.states.get("sensor.robot_filter_left").state == "9"
        assert hass.states.get("select.robot_water_volume").state == "medium"

        image = hass.states.get("image.robot_map")
        assert image is not None and image.state != "unavailable", image
        names = [r["name"] for r in image.attributes["rooms"]]
        assert names == ["Living Room", "Kitchen", "Room 3"]
        json.dumps(dict(image.attributes))
        assert [r["name"] for r in vac.attributes["rooms"]] == names

        # Room cleaning sends the Dreame start-custom action
        action.reset_mock()
        await hass.services.async_call(
            const.DOMAIN, "clean_rooms", {"entity_id": "vacuum.robot", "rooms": [1, 3]},
            blocking=True,
        )
        did, act, params = action.call_args_list[0].args
        assert (did, act) == ("222", const.ACTION_START_CUSTOM)
        assert params[0] == {"piid": 1, "value": 18}
        assert json.loads(params[1]["value"]) == {"selects": [[1, 1, 1, 2, 1], [3, 1, 1, 2, 2]]}

        # Fan speed goes to the suction property
        await hass.services.async_call(
            "vacuum", "set_fan_speed", {"entity_id": "vacuum.robot", "fan_speed": "turbo"},
            blocking=True,
        )
        XiaomiCloud.async_set_prop.assert_awaited_with("222", const.PROP_SUCTION, 3)

        # The "Vacuum" sidebar page shows the card without editing a dashboard
        panel = hass.data["frontend_panels"][const.PANEL_URL_PATH]
        assert panel.sidebar_title == "Vacuum"
        assert panel.config["_panel_custom"]["name"] == const.PANEL_ELEMENT
        assert panel.config["_panel_custom"]["module_url"].startswith(const.CARD_URL)

        assert await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
        assert const.PANEL_URL_PATH not in hass.data["frontend_panels"]


def test_card_file_is_bundled() -> None:
    card = (Path(__file__).resolve().parents[1] / "custom_components" / const.DOMAIN
            / "frontend" / const.CARD_FILENAME)
    assert card.is_file()
