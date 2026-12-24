"""Effect mode select: drive the colour effect without the wheel."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import CeilingLightsConfigEntry
from .core.profile import EffectMode
from .entity import RoomEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: CeilingLightsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    for subentry_id, room in entry.runtime_data.rooms.items():
        async_add_entities([EffectModeSelect(room)], config_subentry_id=subentry_id)


class EffectModeSelect(RoomEntity, SelectEntity):
    _attr_options = [mode.value for mode in EffectMode]

    def __init__(self, room) -> None:
        super().__init__(room, "effect_mode")

    @property
    def current_option(self) -> str:
        return self.room.controller.state.effect_mode.value

    async def async_select_option(self, option: str) -> None:
        await self.room.controller.async_set_effect_mode(EffectMode(option))
