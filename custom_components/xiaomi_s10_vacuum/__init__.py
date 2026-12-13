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
from .const import (
    CARD_FILENAME,
    CARD_URL,
    CONF_COUNTRY,
    DEFAULT_COUNTRY,
    DOMAIN,
    PANEL_ELEMENT,
    PANEL_ICON,
    PANEL_TITLE,
    PANEL_URL_PATH,
)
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
    module_url = f"{CARD_URL}?v={manifest.get('version', '0')}"
    hass.data[f"{DOMAIN}_module_url"] = module_url
    try:
        from homeassistant.components.frontend import add_extra_js_url

        add_extra_js_url(hass, module_url)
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
    await _async_register_panel(hass)
    return True


async def _async_register_panel(hass: HomeAssistant) -> None:
    """Add a "Vacuum" page to the sidebar that shows the map card."""
    if hass.data.get(f"{DOMAIN}_panel"):
        return
    try:
        from homeassistant.components import panel_custom

        await panel_custom.async_register_panel(
            hass,
            frontend_url_path=PANEL_URL_PATH,
            webcomponent_name=PANEL_ELEMENT,
            sidebar_title=PANEL_TITLE,
            sidebar_icon=PANEL_ICON,
            module_url=hass.data.get(f"{DOMAIN}_module_url", CARD_URL),
            require_admin=False,
            config={},
        )
    except Exception:  # noqa: BLE001 - the sidebar page is a convenience
        _LOGGER.exception("Could not add the Vacuum page to the sidebar")
        return
    hass.data[f"{DOMAIN}_panel"] = True


def _async_remove_panel(hass: HomeAssistant) -> None:
    if not hass.data.pop(f"{DOMAIN}_panel", False):
        return
    try:
        from homeassistant.components.frontend import async_remove_panel

        async_remove_panel(hass, PANEL_URL_PATH)
    except Exception:  # noqa: BLE001
        _LOGGER.debug("Could not remove the Vacuum page", exc_info=True)


async def _async_reload(hass: HomeAssistant, entry: S10ConfigEntry) -> None:
    # Token updates also change entry.data; only reload when options change.
    coordinator: S10Coordinator = entry.runtime_data
    if getattr(coordinator, "_options_snapshot", None) != dict(entry.options):
        await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: S10ConfigEntry) -> bool:
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    others = [
        e for e in hass.config_entries.async_loaded_entries(DOMAIN)
        if e.entry_id != entry.entry_id
    ]
    if unloaded and not others:
        _async_remove_panel(hass)
    return unloaded
