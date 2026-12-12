"""Sensors: battery, consumables, cleaning statistics, status."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfArea, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import (
    ERROR_NAMES,
    PROP_BATTERY,
    PROP_CLEANED_AREA,
    PROP_CLEANING_TIME,
    PROP_ERROR,
    PROP_FILTER_HOURS,
    PROP_FILTER_LEFT,
    PROP_MAIN_BRUSH_HOURS,
    PROP_MAIN_BRUSH_LEFT,
    PROP_SIDE_BRUSH_HOURS,
    PROP_SIDE_BRUSH_LEFT,
    PROP_STATE,
    STATE_NAMES,
)
from .entity import S10Entity


@dataclass(frozen=True, kw_only=True)
class S10SensorDescription(SensorEntityDescription):
    prop: tuple[int, int]
    convert: Callable[[Any], Any] | None = None


SENSORS: tuple[S10SensorDescription, ...] = (
    S10SensorDescription(key="battery", prop=PROP_BATTERY, device_class=SensorDeviceClass.BATTERY,
                         native_unit_of_measurement=PERCENTAGE, state_class=SensorStateClass.MEASUREMENT),
    S10SensorDescription(key="robot_state", translation_key="robot_state", prop=PROP_STATE,
                         convert=lambda v: STATE_NAMES.get(v, f"state_{v}")),
    S10SensorDescription(key="error", translation_key="error", prop=PROP_ERROR,
                         convert=lambda v: ERROR_NAMES.get(v, f"error_{v}"),
                         entity_category=EntityCategory.DIAGNOSTIC),
    S10SensorDescription(key="cleaning_time", translation_key="cleaning_time", prop=PROP_CLEANING_TIME,
                         device_class=SensorDeviceClass.DURATION,
                         native_unit_of_measurement=UnitOfTime.MINUTES),
    S10SensorDescription(key="cleaned_area", translation_key="cleaned_area", prop=PROP_CLEANED_AREA,
                         device_class=SensorDeviceClass.AREA,
                         native_unit_of_measurement=UnitOfArea.SQUARE_METERS),
    S10SensorDescription(key="main_brush_left", translation_key="main_brush_left", prop=PROP_MAIN_BRUSH_LEFT,
                         native_unit_of_measurement=PERCENTAGE, entity_category=EntityCategory.DIAGNOSTIC),
    S10SensorDescription(key="main_brush_hours", translation_key="main_brush_hours", prop=PROP_MAIN_BRUSH_HOURS,
                         device_class=SensorDeviceClass.DURATION, native_unit_of_measurement=UnitOfTime.HOURS,
                         entity_category=EntityCategory.DIAGNOSTIC),
    S10SensorDescription(key="side_brush_left", translation_key="side_brush_left", prop=PROP_SIDE_BRUSH_LEFT,
                         native_unit_of_measurement=PERCENTAGE, entity_category=EntityCategory.DIAGNOSTIC),
    S10SensorDescription(key="side_brush_hours", translation_key="side_brush_hours", prop=PROP_SIDE_BRUSH_HOURS,
                         device_class=SensorDeviceClass.DURATION, native_unit_of_measurement=UnitOfTime.HOURS,
                         entity_category=EntityCategory.DIAGNOSTIC),
    S10SensorDescription(key="filter_left", translation_key="filter_left", prop=PROP_FILTER_LEFT,
                         native_unit_of_measurement=PERCENTAGE, entity_category=EntityCategory.DIAGNOSTIC),
    S10SensorDescription(key="filter_hours", translation_key="filter_hours", prop=PROP_FILTER_HOURS,
                         device_class=SensorDeviceClass.DURATION, native_unit_of_measurement=UnitOfTime.HOURS,
                         entity_category=EntityCategory.DIAGNOSTIC),
)


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    coordinator = entry.runtime_data
    async_add_entities(S10Sensor(coordinator, d) for d in SENSORS)


class S10Sensor(S10Entity, SensorEntity):
    entity_description: S10SensorDescription

    def __init__(self, coordinator, description: S10SensorDescription) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> Any:
        value = self.coordinator.prop(self.entity_description.prop)
        if value is None:
            return None
        if self.entity_description.convert:
            return self.entity_description.convert(value)
        return value
