"""Base entity: one device per room profile."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import DOMAIN, TITLE
from .runtime import RoomRuntime


class RoomEntity(Entity):
    """Refreshed whenever the room's controller changes state."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, room: RoomRuntime, key: str) -> None:
        self.room = room
        self._attr_translation_key = key
        self._attr_unique_id = f"{room.subentry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, room.subentry_id)},
            name=room.title,
            manufacturer=TITLE,
            model="Room colour profile",
            entry_type=DeviceEntryType.SERVICE,
        )

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self.room.controller.add_listener(self.async_write_ha_state))
