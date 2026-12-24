"""The entry flow and the room colour profile sub-entry flow."""

from __future__ import annotations

from homeassistant.config_entries import SOURCE_RECONFIGURE, SOURCE_USER
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er

from custom_components.ceiling_lights.const import DOMAIN, SUBENTRY_ROOM_PROFILE
from tests.ha.common import (
    BEDROOM_LIGHTS,
    LIVING_LIGHTS,
    add_wheel,
    fake_lights,
    room,
    setup_entry,
    upstream_entry,
)


async def _start(hass: HomeAssistant, entry_id: str):
    return await hass.config_entries.subentries.async_init(
        (entry_id, SUBENTRY_ROOM_PROFILE), context={"source": SOURCE_USER}
    )


def _input(device_id: str, lights: list[str], name: str = "Living room", **behaviour):
    return {"name": name, "wheel": device_id, "lights": lights, "behaviour": behaviour}


async def test_user_flow_creates_the_single_entry(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Ceiling Lights"

    again = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert again["type"] is FlowResultType.ABORT
    assert again["reason"] == "single_instance_allowed"


async def test_add_room_profile_with_defaults(hass: HomeAssistant) -> None:
    upstream = upstream_entry(hass)
    device_id, _ = add_wheel(hass, upstream, "11", "Living wheel")
    registered = er.async_get(hass).async_get_or_create(
        "light", "test", "living_1", suggested_object_id="living_1"
    )
    fake_lights(hass, LIVING_LIGHTS)
    entry = await setup_entry(hass)

    result = await _start(hass, entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], _input(device_id, LIVING_LIGHTS, name="  Living room ")
    )
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    subentry = next(iter(entry.subentries.values()))
    assert subentry.title == "Living room"
    assert subentry.unique_id == device_id
    assert dict(subentry.data) == {
        "wheel": device_id,
        # Registered lights are kept by registry ID so a rename keeps working.
        "lights": [registered.id, "light.living_2", "light.living_3"],
        "brightness_step": 5,
        "hue_step": 10,
        "saturation_step": 8,
        "brightness_floor": 5,
        "white_kelvin": 3600,
        "transition": 0.1,
        "verify_delay": 0.4,
    }
    assert hass.states.get("select.living_room_effect_mode").state == "off"


async def test_room_profile_validation_errors(hass: HomeAssistant) -> None:
    upstream = upstream_entry(hass, bindings=[{"node_id": "22", "channel": "2", "target": "x"}])
    complete, _ = add_wheel(hass, upstream, "11", "Living wheel")
    partial, _ = add_wheel(hass, upstream, "33", "Broken wheel", channels=(1, 3))
    bound, _ = add_wheel(hass, upstream, "22", "Bound wheel")
    used, _ = add_wheel(hass, upstream, "44", "Used wheel")
    entry = await setup_entry(hass, room("used_room", "Bedroom", used, BEDROOM_LIGHTS))

    cases = [
        (_input(complete, [], name=" "), {"name": "name_required", "lights": "lights_required"}),
        (_input(partial, LIVING_LIGHTS), {"wheel": "wheel_channels_missing"}, "2"),
        (_input(bound, LIVING_LIGHTS), {"wheel": "channel_conflict"}, "2"),
        (_input(used, LIVING_LIGHTS), {"wheel": "wheel_in_use"}),
    ]
    for user_input, errors, *channels in cases:
        result = await _start(hass, entry.entry_id)
        result = await hass.config_entries.subentries.async_configure(result["flow_id"], user_input)
        assert result["type"] is FlowResultType.FORM
        assert result["errors"] == errors
        if channels:
            assert result["description_placeholders"]["channels"] == channels[0]


async def test_reconfigure_updates_lights_and_options(hass: HomeAssistant) -> None:
    upstream = upstream_entry(hass)
    device_id, _ = add_wheel(hass, upstream, "11", "Living wheel")
    fake_lights(hass, LIVING_LIGHTS)
    entry = await setup_entry(hass, room("living", "Living room", device_id, LIVING_LIGHTS))

    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, SUBENTRY_ROOM_PROFILE),
        context={"source": SOURCE_RECONFIGURE, "subentry_id": "living"},
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reconfigure"
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        _input(device_id, LIVING_LIGHTS[:2], name="Lounge", hue_step=15, white_kelvin=2700),
    )
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    subentry = entry.subentries["living"]
    assert subentry.title == "Lounge"
    assert subentry.data["lights"] == LIVING_LIGHTS[:2]
    assert subentry.data["hue_step"] == 15
    assert subentry.data["white_kelvin"] == 2700
    # The entry reloaded with the new settings.
    assert entry.runtime_data.rooms["living"].options.hue_step == 15


async def test_reconfigure_may_keep_its_own_wheel(hass: HomeAssistant) -> None:
    upstream = upstream_entry(hass)
    device_id, _ = add_wheel(hass, upstream, "11", "Living wheel")
    entry = await setup_entry(hass, room("living", "Living room", device_id, LIVING_LIGHTS))
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, SUBENTRY_ROOM_PROFILE),
        context={"source": SOURCE_RECONFIGURE, "subentry_id": "living"},
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], _input(device_id, LIVING_LIGHTS)
    )
    assert result["type"] is FlowResultType.ABORT
