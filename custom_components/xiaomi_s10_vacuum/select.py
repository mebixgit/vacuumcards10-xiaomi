"""Selects: suction level, water volume, cleaning mode."""
from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import (
    CLEANING_MODES,
    PROP_CLEANING_MODE,
    PROP_SUCTION,
    PROP_WATER,
    SUCTION_LEVELS,
    WATER_VOLUMES,
)
from .entity import S10Entity

SELECTS = (
    ("suction_level", PROP_SUCTION, SUCTION_LEVELS),
    ("water_volume", PROP_WATER, WATER_VOLUMES),
    ("cleaning_mode", PROP_CLEANING_MODE, CLEANING_MODES),
)


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    coordinator = entry.runtime_data
    async_add_entities(S10Select(coordinator, key, prop, values) for key, prop, values in SELECTS)


class S10Select(S10Entity, SelectEntity):
    def __init__(self, coordinator, key, prop, values: dict[int, str]) -> None:
        super().__init__(coordinator, key)
        self._attr_translation_key = key
        self._prop = prop
        self._values = values
        self._attr_options = list(values.values())

    @property
    def available(self) -> bool:
        return super().available and self.coordinator.prop(self._prop) is not None

    @property
    def current_option(self) -> str | None:
        return self._values.get(self.coordinator.prop(self._prop))

    async def async_select_option(self, option: str) -> None:
        value = next(k for k, v in self._values.items() if v == option)
        await self.coordinator.async_set(self._prop, value)
