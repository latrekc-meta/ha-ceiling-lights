"""Shared helpers for Home Assistant framework tests.

The wheel integration is simulated by its registry footprint only: a config
entry, a device and three channel event entities with its unique ID scheme.
Lights are simulated by light services that update the bulb states, as real
bulbs would report back.
"""

from __future__ import annotations

import itertools
from dataclasses import asdict
from datetime import timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_UNKNOWN
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.ceiling_lights.const import (
    CONF_LIGHTS,
    CONF_WHEEL,
    DOMAIN,
    SUBENTRY_ROOM_PROFILE,
    UPSTREAM_DOMAIN,
)
from custom_components.ceiling_lights.core.profile import BulbState, Options
from tests.fakes import applied

LIVING_LIGHTS = [f"light.living_{n}" for n in range(1, 4)]
BEDROOM_LIGHTS = ["light.bedroom_1", "light.bedroom_2"]

_stamps = itertools.count(1)


def upstream_entry(hass: HomeAssistant, bindings: list[dict[str, Any]] = ()) -> MockConfigEntry:
    """The wheel integration's config entry, with optional binding sub-entries."""
    entry = MockConfigEntry(
        domain=UPSTREAM_DOMAIN,
        title="IKEA BILRESA",
        subentries_data=[
            {
                "data": binding,
                "subentry_type": "binding",
                "title": f"Channel {binding['channel']}",
                "unique_id": None,
            }
            for binding in bindings
        ],
    )
    entry.add_to_hass(hass)
    return entry


def add_wheel(
    hass: HomeAssistant,
    upstream: ConfigEntry,
    node: str,
    name: str,
    channels: tuple[int, ...] = (1, 2, 3),
) -> tuple[str, dict[int, str]]:
    """A wheel device and its channel event entities; returns (device_id, channels)."""
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=upstream.entry_id,
        identifiers={("matter", f"node_{node}")},
        name=name,
    )
    registry = er.async_get(hass)
    entities = {}
    for channel in channels:
        entry = registry.async_get_or_create(
            "event",
            UPSTREAM_DOMAIN,
            f"{node}_ch{channel}",
            config_entry=upstream,
            device_id=device.id,
            suggested_object_id=f"{name.lower().replace(' ', '_')}_channel_{channel}",
        )
        hass.states.async_set(entry.entity_id, STATE_UNKNOWN)
        entities[channel] = entry.entity_id
    return device.id, entities


def fire(hass: HomeAssistant, entity_id: str, event_type: str, **attributes: Any) -> None:
    """A wheel event as the event entity reports it: state = event timestamp."""
    stamp = dt_util.utcnow() + timedelta(milliseconds=next(_stamps))
    hass.states.async_set(
        entity_id,
        stamp.isoformat(timespec="milliseconds"),
        {"event_type": event_type, **attributes},
    )


def _attributes(bulb: BulbState) -> dict[str, Any]:
    if bulb.state != "on":
        return {}
    return {
        "brightness": bulb.brightness,
        "hs_color": bulb.hs_color,
        "color_temp_kelvin": bulb.color_temp_kelvin,
        "color_mode": bulb.color_mode,
    }


def fake_lights(hass: HomeAssistant, entity_ids: list[str]) -> list[ServiceCall]:
    """Light services that record each call and make the bulbs follow it."""
    calls: list[ServiceCall] = []
    for entity_id in entity_ids:
        hass.states.async_set(entity_id, "off")

    async def handle(call: ServiceCall) -> None:
        calls.append(call)
        for entity_id in call.data["entity_id"]:
            state = hass.states.get(entity_id)
            if state is None or state.state == "unavailable":
                continue
            current = BulbState(
                state.state,
                state.attributes.get("brightness"),
                state.attributes.get("hs_color"),
                state.attributes.get("color_temp_kelvin"),
                state.attributes.get("color_mode"),
            )
            after = applied(current, call.service, call.data)
            hass.states.async_set(entity_id, after.state, _attributes(after))

    if not hass.services.has_service("light", "turn_on"):
        hass.services.async_register("light", "turn_on", handle)
        hass.services.async_register("light", "turn_off", handle)
    return calls


def room(
    subentry_id: str, title: str, device_id: str, lights: list[str], **options: Any
) -> dict[str, Any]:
    return {
        "subentry_id": subentry_id,
        "data": {
            CONF_WHEEL: device_id,
            CONF_LIGHTS: lights,
            **{**asdict(Options()), **options},
        },
        "subentry_type": SUBENTRY_ROOM_PROFILE,
        "title": title,
        "unique_id": device_id,
    }


async def setup_entry(hass: HomeAssistant, *rooms: dict[str, Any]) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, title="Ceiling Lights", subentries_data=list(rooms))
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry
