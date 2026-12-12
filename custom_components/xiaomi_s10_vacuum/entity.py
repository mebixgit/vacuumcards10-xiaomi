"""Base entity."""
from __future__ import annotations

from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .coordinator import S10Coordinator


class S10Entity(CoordinatorEntity[S10Coordinator]):
    _attr_has_entity_name = True

    def __init__(self, coordinator: S10Coordinator, key: str) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.did}_{key}"
        self._attr_device_info = coordinator.device_info
