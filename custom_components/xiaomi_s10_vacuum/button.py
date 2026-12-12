"""Buttons: locate, refresh map, consumable resets, auto-empty."""
from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import (
    ACTION_AUTO_EMPTY,
    ACTION_LOCATE,
    ACTION_RESET_FILTER,
    ACTION_RESET_MAIN_BRUSH,
    ACTION_RESET_SIDE_BRUSH,
)
from .entity import S10Entity

BUTTONS = (
    ("locate", ACTION_LOCATE, None),
    ("auto_empty", ACTION_AUTO_EMPTY, None),
    ("reset_main_brush", ACTION_RESET_MAIN_BRUSH, EntityCategory.CONFIG),
    ("reset_side_brush", ACTION_RESET_SIDE_BRUSH, EntityCategory.CONFIG),
    ("reset_filter", ACTION_RESET_FILTER, EntityCategory.CONFIG),
)


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    coordinator = entry.runtime_data
    entities: list[ButtonEntity] = [S10Button(coordinator, *b) for b in BUTTONS]
    entities.append(S10RefreshMapButton(coordinator))
    async_add_entities(entities)


class S10Button(S10Entity, ButtonEntity):
    def __init__(self, coordinator, key, action, category) -> None:
        super().__init__(coordinator, key)
        self._attr_translation_key = key
        self._attr_entity_category = category
        self._action = action
        # Not every S10+ dock can empty the bin; enable it only if yours does.
        self._attr_entity_registry_enabled_default = key != "auto_empty"

    async def async_press(self) -> None:
        await self.coordinator.async_action(self._action)


class S10RefreshMapButton(S10Entity, ButtonEntity):
    _attr_translation_key = "refresh_map"

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "refresh_map")

    async def async_press(self) -> None:
        await self.coordinator.async_refresh_map(force=True)
