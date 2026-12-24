"""Hue, saturation and brightness of a room profile."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import DEGREE, PERCENTAGE
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import CeilingLightsConfigEntry
from .entity import RoomEntity


@dataclass(frozen=True)
class _Value:
    key: str
    maximum: float
    unit: str


VALUES = (
    _Value("hue", 359, DEGREE),
    _Value("saturation", 100, PERCENTAGE),
    _Value("brightness", 100, PERCENTAGE),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: CeilingLightsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    for subentry_id, room in entry.runtime_data.rooms.items():
        async_add_entities(
            [RoomValueNumber(room, value) for value in VALUES], config_subentry_id=subentry_id
        )


class RoomValueNumber(RoomEntity, NumberEntity):
    """Setting a value applies it at once, unless the colour effect is running."""

    _attr_mode = NumberMode.BOX
    _attr_native_min_value = 0
    _attr_native_step = 1

    def __init__(self, room, value: _Value) -> None:
        super().__init__(room, value.key)
        self._key = value.key
        self._attr_native_max_value = value.maximum
        self._attr_native_unit_of_measurement = value.unit

    @property
    def native_value(self) -> float:
        value = round(float(getattr(self.room.controller.state, self._key)), 1)
        return int(value) if value.is_integer() else value

    async def async_set_native_value(self, value: float) -> None:
        self.room.controller.set_value(self._key, value)
