"""Xiaomi Robot Vacuum S10+ — cloud integration with map and management card."""
from __future__ import annotations

import json
import logging
from pathlib import Path

from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.typing import ConfigType

from .config_flow import _session_from
from .const import CARD_FILENAME, CARD_URL, CONF_COUNTRY, DEFAULT_COUNTRY, DOMAIN
from .coordinator import S10Coordinator
from .xiaomi_cloud import XiaomiCloud

_LOGGER = logging.getLogger(__name__)

PLATFORMS = [Platform.VACUUM, Platform.SENSOR, Platform.IMAGE, Platform.BUTTON, Platform.SELECT]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

type S10ConfigEntry = ConfigEntry[S10Coordinator]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Serve the bundled Lovelace card and load it on every dashboard."""
    card = Path(__file__).parent / "frontend" / CARD_FILENAME
    manifest_path = Path(__file__).parent / "manifest.json"
    manifest = json.loads(await hass.async_add_executor_job(manifest_path.read_text, "utf8"))
    await hass.http.async_register_static_paths(
        [StaticPathConfig(CARD_URL, str(card), True)]
    )
    try:
        from homeassistant.components.frontend import add_extra_js_url

        add_extra_js_url(hass, f"{CARD_URL}?v={manifest.get('version', '0')}")
    except Exception:  # noqa: BLE001
        _LOGGER.warning(
            "Could not auto-load the map card; add %s as a dashboard resource", CARD_URL
        )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: S10ConfigEntry) -> bool:
    cloud = XiaomiCloud(
        async_create_clientsession(hass),
        _session_from(entry.data),
        entry.data.get(CONF_COUNTRY, DEFAULT_COUNTRY),
    )
    coordinator = S10Coordinator(hass, entry, cloud)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    hass.async_create_task(coordinator.async_refresh_map(force=True))
    return True


async def _async_reload(hass: HomeAssistant, entry: S10ConfigEntry) -> None:
    # Token updates also change entry.data; only reload when options change.
    coordinator: S10Coordinator = entry.runtime_data
    if getattr(coordinator, "_options_snapshot", None) != dict(entry.options):
        await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: S10ConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
