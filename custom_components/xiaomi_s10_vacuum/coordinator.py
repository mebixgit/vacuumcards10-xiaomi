"""Data coordinator: polls MIoT properties and refreshes the cloud map."""
from __future__ import annotations

import json
import logging
import time
from datetime import timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from . import dreame_map
from .const import (
    ACTION_REQUEST_MAP,
    ACTION_START_CUSTOM,
    ACTIVE_STATES,
    CONF_DEVICE_NAME,
    CONF_DID,
    CONF_MAC,
    CONF_MODEL,
    CONF_PASS_TOKEN,
    CONF_SERVICE_TOKEN,
    CONF_SSECURITY,
    CUSTOM_PARAMS_PIID,
    CUSTOM_SEGMENT_CLEANING,
    CUSTOM_ZONE_CLEANING,
    DOMAIN,
    MAP_INTERVAL_ACTIVE,
    MAP_INTERVAL_IDLE,
    POLLED_PROPS,
    PROP_FRAME_INFO,
    PROP_OBJECT_NAME,
    PROP_STATE,
    PROP_STATUS,
    PROP_SUCTION,
    PROP_WATER,
    SCAN_INTERVAL_SECONDS,
    SUPPORTED_MODELS,
)
from .xiaomi_cloud import XiaomiAuthError, XiaomiCloud, XiaomiCloudError

_LOGGER = logging.getLogger(__name__)

OPT_MAP_AES_IV = "map_aes_iv"


class S10Coordinator(DataUpdateCoordinator[dict[tuple[int, int], Any]]):
    """Owns the cloud client, the latest properties and the latest map."""

    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, cloud: XiaomiCloud) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            config_entry=entry,
            update_interval=timedelta(seconds=SCAN_INTERVAL_SECONDS),
        )
        self.cloud = cloud
        self.did: str = entry.data[CONF_DID]
        self.model: str = entry.data.get(CONF_MODEL, "")
        self.map: dreame_map.VacuumMap | None = None
        self.map_error: str | None = None
        self.map_updated: float = 0
        self._last_object_name: str | None = None
        self._saved_frame: dreame_map.Frame | None = None
        self._map_listeners: list = []
        self._map_busy = False
        self._options_snapshot = dict(entry.options)

    @property
    def device_info(self) -> DeviceInfo:
        data = self.config_entry.data
        return DeviceInfo(
            identifiers={(DOMAIN, self.did)},
            name=data.get(CONF_DEVICE_NAME) or "Xiaomi Robot Vacuum S10+",
            manufacturer="Xiaomi (Dreame)",
            model=SUPPORTED_MODELS.get(self.model, self.model),
            connections={("mac", data[CONF_MAC])} if data.get(CONF_MAC) else set(),
        )

    def prop(self, key: tuple[int, int], default: Any = None) -> Any:
        return (self.data or {}).get(key, default)

    @property
    def is_active(self) -> bool:
        return self.prop(PROP_STATE) in ACTIVE_STATES or self.prop(PROP_STATUS) in (2, 4, 5, 18, 19, 20, 21)

    # -- polling ------------------------------------------------------------
    async def _async_update_data(self) -> dict[tuple[int, int], Any]:
        try:
            values = await self.cloud.async_get_props(self.did, POLLED_PROPS)
        except XiaomiAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except XiaomiCloudError as err:
            raise UpdateFailed(str(err)) from err
        finally:
            self._persist_session()

        if not values:
            raise UpdateFailed("The vacuum did not answer (offline?)")

        interval = MAP_INTERVAL_ACTIVE if self._active(values) else MAP_INTERVAL_IDLE
        if time.monotonic() - self.map_updated >= interval:
            self.hass.async_create_task(self.async_refresh_map())
        return values

    @staticmethod
    def _active(values: dict) -> bool:
        return values.get(PROP_STATE) in ACTIVE_STATES or values.get(PROP_STATUS) in (2, 4, 5, 18, 19, 20, 21)

    def _persist_session(self) -> None:
        """Store renewed tokens so a restart does not need a new sign-in."""
        s = self.cloud.session
        data = self.config_entry.data
        if (data.get(CONF_SERVICE_TOKEN) != s.service_token
                or data.get(CONF_SSECURITY) != s.ssecurity
                or data.get(CONF_PASS_TOKEN) != s.pass_token):
            self.hass.config_entries.async_update_entry(
                self.config_entry,
                data={**data, CONF_SERVICE_TOKEN: s.service_token,
                      CONF_SSECURITY: s.ssecurity, CONF_PASS_TOKEN: s.pass_token},
            )

    # -- map ------------------------------------------------------------------
    def async_add_map_listener(self, callback):
        self._map_listeners.append(callback)

        def remove() -> None:
            self._map_listeners.remove(callback)

        return remove

    async def async_refresh_map(self, force: bool = False) -> None:
        if self._map_busy:
            return
        self._map_busy = True
        self.map_updated = time.monotonic()
        try:
            await self._async_refresh_map(force)
        finally:
            self._map_busy = False

    async def _async_refresh_map(self, force: bool) -> None:
        try:
            object_name = await self._async_object_name(force)
            if not object_name:
                self.map_error = "The cloud returned no map yet"
                return
            name, key = dreame_map.split_object_name(object_name)
            url = await self.cloud.async_get_file_url(name)
            if not url:
                self.map_error = "The cloud returned no download URL for the map"
                return
            text = await self.cloud.async_download_text(url)
            iv = self.config_entry.options.get(OPT_MAP_AES_IV) or None
            new_map = await self.hass.async_add_executor_job(self._decode, text, key, iv)
        except (XiaomiCloudError, dreame_map.MapDecodeError) as err:
            self.map_error = str(err)
            _LOGGER.warning("Map refresh failed: %s", err)
            return
        except Exception:  # noqa: BLE001 - never kill the coordinator over a map
            self.map_error = "Unexpected error while decoding the map (see log)"
            _LOGGER.exception("Unexpected error while refreshing the map")
            return
        self.map = new_map
        self.map_error = None
        for listener in list(self._map_listeners):
            listener()

    def _decode(self, text: str, key: str | None, iv: str | None) -> dreame_map.VacuumMap:
        frame, saved = dreame_map.decode_map(text, key, iv, self._saved_frame)
        if saved is not None:
            self._saved_frame = saved
        return dreame_map.render_map(frame, saved)

    async def _async_object_name(self, force: bool) -> str | None:
        """Ask the robot to upload a full frame; fall back to the cloud history."""
        frame_info = json.dumps({"req_type": 1, "frame_type": "I", "force_type": 1},
                                separators=(",", ":"))
        try:
            result = await self.cloud.async_action(
                self.did, ACTION_REQUEST_MAP,
                [{"piid": PROP_FRAME_INFO[1], "value": frame_info}],
            )
            for item in (result or {}).get("out", []) if isinstance(result, dict) else []:
                if isinstance(item, dict) and item.get("piid") == PROP_OBJECT_NAME[1] and item.get("value"):
                    self._last_object_name = str(item["value"])
                    return self._last_object_name
        except XiaomiCloudError as err:
            _LOGGER.debug("request-map action failed (%s); using cloud history", err)

        value = await self.cloud.async_get_last_prop_value(self.did, PROP_OBJECT_NAME)
        if value:
            self._last_object_name = str(value)
        return self._last_object_name

    # -- commands -------------------------------------------------------------
    async def async_action(self, action: tuple[int, int], params: list | None = None) -> None:
        try:
            await self.cloud.async_action(self.did, action, params)
        except XiaomiAuthError as err:
            self.config_entry.async_start_reauth(self.hass)
            raise HomeAssistantError(f"Xiaomi sign-in expired: {err}") from err
        except XiaomiCloudError as err:
            raise HomeAssistantError(str(err)) from err
        await self.async_request_refresh()

    async def async_set(self, prop: tuple[int, int], value: Any) -> None:
        try:
            await self.cloud.async_set_prop(self.did, prop, value)
        except XiaomiCloudError as err:
            raise HomeAssistantError(str(err)) from err
        if self.data is not None:
            self.data[prop] = value
            self.async_update_listeners()
        await self.async_request_refresh()

    async def async_clean_rooms(self, rooms: list[int], repeats: int = 1,
                                suction: int | None = None, water: int | None = None) -> None:
        if not rooms:
            raise HomeAssistantError("No rooms selected")
        suction = self.prop(PROP_SUCTION, 1) if suction is None else suction
        water = self.prop(PROP_WATER, 2) if water is None else water
        selects = [[int(r), int(repeats), int(suction), int(water), i + 1]
                   for i, r in enumerate(rooms)]
        await self.async_action(ACTION_START_CUSTOM, [
            {"piid": 1, "value": CUSTOM_SEGMENT_CLEANING},
            {"piid": CUSTOM_PARAMS_PIID,
             "value": json.dumps({"selects": selects}, separators=(",", ":"))},
        ])
        self.hass.async_create_task(self._refresh_map_soon())

    async def async_clean_zones(self, zones: list[list[int]], repeats: int = 1,
                                suction: int | None = None, water: int | None = None) -> None:
        if not zones:
            raise HomeAssistantError("No zone given")
        suction = self.prop(PROP_SUCTION, 1) if suction is None else suction
        water = self.prop(PROP_WATER, 2) if water is None else water
        areas = []
        for z in zones:
            x0, y0, x1, y1 = (int(v) for v in z[:4])
            areas.append([min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1),
                          int(repeats), int(suction), int(water)])
        await self.async_action(ACTION_START_CUSTOM, [
            {"piid": 1, "value": CUSTOM_ZONE_CLEANING},
            {"piid": CUSTOM_PARAMS_PIID,
             "value": json.dumps({"areas": areas}, separators=(",", ":"))},
        ])
        self.hass.async_create_task(self._refresh_map_soon())

    async def _refresh_map_soon(self) -> None:
        import asyncio

        await asyncio.sleep(5)
        await self.async_refresh_map(force=True)
