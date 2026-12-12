"""Map image entity (rendered PNG + room geometry for the card)."""
from __future__ import annotations

from typing import Any

from homeassistant.components.image import ImageEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from .entity import S10Entity


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    async_add_entities([S10MapImage(hass, entry.runtime_data)])


class S10MapImage(S10Entity, ImageEntity):
    _attr_translation_key = "map"
    _attr_content_type = "image/png"
    # Room rectangles can be large; keep them out of the recorder database.
    _unrecorded_attributes = frozenset({
        "rooms", "calibration", "calibration_points", "no_go_zones",
        "no_mop_zones", "virtual_walls", "robot", "charger", "active_rooms",
    })

    def __init__(self, hass: HomeAssistant, coordinator) -> None:
        S10Entity.__init__(self, coordinator, "map")
        ImageEntity.__init__(self, hass)
        self._attr_image_last_updated = None

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self.coordinator.async_add_map_listener(self._on_map))
        if self.coordinator.map is not None:
            self._on_map()

    @callback
    def _on_map(self) -> None:
        self._attr_image_last_updated = dt_util.utcnow()
        self.async_write_ha_state()

    @property
    def available(self) -> bool:
        return self.coordinator.map is not None

    async def async_image(self) -> bytes | None:
        return self.coordinator.map.image if self.coordinator.map else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        attrs: dict[str, Any] = {"map_error": self.coordinator.map_error}
        if self.coordinator.map:
            attrs.update(self.coordinator.map.attributes())
        return attrs
