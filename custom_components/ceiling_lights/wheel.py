"""Find a wheel's channel event entities and bindings that also drive them.

Only the wheel integration's public surface is used: its event entities in
the entity registry (unique ID ``<node>_ch<channel>``) and its binding
sub-entries (``node_id`` / ``channel``).
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .const import (
    UPSTREAM_BINDING_SUBENTRY,
    UPSTREAM_CHANNEL,
    UPSTREAM_DOMAIN,
    UPSTREAM_NODE_ID,
)
from .core.profile import CHANNELS

_CHANNEL_UNIQUE_ID = re.compile(r"^(?P<node>.+)_ch(?P<channel>\d+)$")


@dataclass(frozen=True)
class Wheel:
    """A wheel's node and its channel event entities by channel number."""

    node_id: str | None
    channels: dict[int, str]

    @property
    def complete(self) -> bool:
        return all(channel in self.channels for channel in CHANNELS)

    @property
    def missing(self) -> list[int]:
        return [channel for channel in CHANNELS if channel not in self.channels]


def resolve_wheel(hass: HomeAssistant, device_id: str) -> Wheel:
    registry = er.async_get(hass)
    node_id: str | None = None
    channels: dict[int, str] = {}
    for entry in er.async_entries_for_device(registry, device_id, include_disabled_entities=True):
        if entry.platform != UPSTREAM_DOMAIN or entry.domain != "event":
            continue
        match = _CHANNEL_UNIQUE_ID.match(entry.unique_id)
        if match is None:
            continue
        channel = int(match["channel"])
        if channel in CHANNELS:
            node_id = match["node"]
            channels[channel] = entry.entity_id
    return Wheel(node_id=node_id, channels=channels)


def binding_conflicts(hass: HomeAssistant, wheel: Wheel) -> list[int]:
    """Channels of this wheel that a wheel-integration binding also drives."""
    if wheel.node_id is None:
        return []
    taken: set[int] = set()
    for entry in hass.config_entries.async_entries(UPSTREAM_DOMAIN):
        for subentry in entry.subentries.values():
            if subentry.subentry_type != UPSTREAM_BINDING_SUBENTRY:
                continue
            if str(subentry.data.get(UPSTREAM_NODE_ID)) != wheel.node_id:
                continue
            try:
                channel = int(subentry.data.get(UPSTREAM_CHANNEL))
            except (TypeError, ValueError):
                continue
            if channel in wheel.channels:
                taken.add(channel)
    return sorted(taken)


def format_channels(channels: Iterable[int]) -> str:
    return ", ".join(str(channel) for channel in channels)
