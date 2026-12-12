"""Vacuum entity."""
from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.components.vacuum import (
    StateVacuumEntity,
    VacuumActivity,
    VacuumEntityFeature,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv, entity_platform
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import (
    ACTION_CHARGE,
    ACTION_LOCATE,
    ACTION_PAUSE,
    ACTION_START,
    ACTION_STOP,
    ERROR_NAMES,
    PROP_BATTERY,
    PROP_CHARGING,
    PROP_CLEANED_AREA,
    PROP_CLEANING_MODE,
    PROP_CLEANING_TIME,
    PROP_ERROR,
    PROP_STATE,
    PROP_STATUS,
    PROP_SUCTION,
    PROP_WATER,
    STATE_NAMES,
    STATUS_NAMES,
    SUCTION_LEVELS,
    WATER_VOLUMES,
    CLEANING_MODES,
)
from .entity import S10Entity

CLEANING = {1, 7, 11, 12, 15, 25, 27}
RETURNING = {5, 10, 28}
DOCKED = {6, 13, 22, 24, 34}

ZONE = vol.All(vol.ExactSequence([vol.Coerce(int)] * 4))
SERVICE_SCHEMA_ROOMS = {
    vol.Required("rooms"): vol.All(cv.ensure_list, [vol.Coerce(int)]),
    vol.Optional("repeats", default=1): vol.All(vol.Coerce(int), vol.Range(1, 3)),
    vol.Optional("suction"): vol.All(vol.Coerce(int), vol.Range(0, 3)),
    vol.Optional("water"): vol.All(vol.Coerce(int), vol.Range(1, 3)),
}
SERVICE_SCHEMA_ZONE = {
    vol.Required("zones"): vol.All(
        lambda v: [v] if v and not isinstance(v[0], (list, tuple)) else v, [ZONE]
    ),
    vol.Optional("repeats", default=1): vol.All(vol.Coerce(int), vol.Range(1, 3)),
    vol.Optional("suction"): vol.All(vol.Coerce(int), vol.Range(0, 3)),
    vol.Optional("water"): vol.All(vol.Coerce(int), vol.Range(1, 3)),
}


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    async_add_entities([S10Vacuum(entry.runtime_data)])
    platform = entity_platform.async_get_current_platform()
    platform.async_register_entity_service("clean_rooms", SERVICE_SCHEMA_ROOMS, "async_clean_rooms")
    platform.async_register_entity_service("clean_zone", SERVICE_SCHEMA_ZONE, "async_clean_zone")
    platform.async_register_entity_service("refresh_map", {}, "async_refresh_map")


class S10Vacuum(S10Entity, StateVacuumEntity):
    _attr_name = None
    _attr_translation_key = "vacuum"
    _attr_fan_speed_list = list(SUCTION_LEVELS.values())
    _attr_supported_features = (
        VacuumEntityFeature.START
        | VacuumEntityFeature.PAUSE
        | VacuumEntityFeature.STOP
        | VacuumEntityFeature.RETURN_HOME
        | VacuumEntityFeature.LOCATE
        | VacuumEntityFeature.FAN_SPEED
        | VacuumEntityFeature.STATE
    )

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "vacuum")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            self.coordinator.async_add_map_listener(self.async_write_ha_state)
        )

    @property
    def activity(self) -> VacuumActivity | None:
        state = self.coordinator.prop(PROP_STATE)
        if state is None:
            return None
        if state == 4:
            return VacuumActivity.ERROR
        if state in CLEANING:
            return VacuumActivity.CLEANING
        if state in RETURNING:
            return VacuumActivity.RETURNING
        if state == 3:
            return VacuumActivity.PAUSED
        if state in DOCKED or self.coordinator.prop(PROP_CHARGING) in (1, 3):
            return VacuumActivity.DOCKED
        return VacuumActivity.IDLE

    @property
    def fan_speed(self) -> str | None:
        return SUCTION_LEVELS.get(self.coordinator.prop(PROP_SUCTION))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        c = self.coordinator
        rooms = []
        if c.map:
            rooms = [{"id": r.id, "name": r.name} for r in c.map.rooms.values()]
        return {
            "robot_state": STATE_NAMES.get(c.prop(PROP_STATE), c.prop(PROP_STATE)),
            "status": STATUS_NAMES.get(c.prop(PROP_STATUS), c.prop(PROP_STATUS)),
            "error": ERROR_NAMES.get(c.prop(PROP_ERROR), c.prop(PROP_ERROR)),
            "battery_level": c.prop(PROP_BATTERY),
            "cleaning_time_min": c.prop(PROP_CLEANING_TIME),
            "cleaned_area_m2": c.prop(PROP_CLEANED_AREA),
            "water_volume": WATER_VOLUMES.get(c.prop(PROP_WATER)),
            "cleaning_mode": CLEANING_MODES.get(c.prop(PROP_CLEANING_MODE)),
            "rooms": rooms,
            "map_error": c.map_error,
        }

    async def async_start(self) -> None:
        await self.coordinator.async_action(ACTION_START)

    async def async_pause(self) -> None:
        await self.coordinator.async_action(ACTION_PAUSE)

    async def async_stop(self, **kwargs: Any) -> None:
        await self.coordinator.async_action(ACTION_STOP)

    async def async_return_to_base(self, **kwargs: Any) -> None:
        await self.coordinator.async_action(ACTION_CHARGE)

    async def async_locate(self, **kwargs: Any) -> None:
        await self.coordinator.async_action(ACTION_LOCATE)

    async def async_set_fan_speed(self, fan_speed: str, **kwargs: Any) -> None:
        value = next(k for k, v in SUCTION_LEVELS.items() if v == fan_speed)
        await self.coordinator.async_set(PROP_SUCTION, value)

    async def async_clean_rooms(self, rooms, repeats=1, suction=None, water=None) -> None:
        await self.coordinator.async_clean_rooms(rooms, repeats, suction, water)

    async def async_clean_zone(self, zones, repeats=1, suction=None, water=None) -> None:
        await self.coordinator.async_clean_zones(zones, repeats, suction, water)

    async def async_refresh_map(self) -> None:
        await self.coordinator.async_refresh_map(force=True)
