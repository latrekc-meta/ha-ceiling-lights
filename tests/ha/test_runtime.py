"""Room profiles running inside Home Assistant."""

from __future__ import annotations

import random
from datetime import timedelta

import pytest
from homeassistant.config_entries import ConfigEntryState, ConfigSubentry
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.util import dt as dt_util

from custom_components.ceiling_lights import runtime
from custom_components.ceiling_lights.const import DOMAIN
from tests.fakes import FakeClock, settle
from tests.ha.common import (
    BEDROOM_LIGHTS,
    LIVING_LIGHTS,
    add_wheel,
    fake_lights,
    fire,
    room,
    setup_entry,
    upstream_entry,
)


@pytest.fixture
def clock(monkeypatch) -> FakeClock:
    clock = FakeClock()
    monkeypatch.setattr(runtime, "make_clock", lambda: clock)
    monkeypatch.setattr(runtime, "make_rng", lambda: random.Random(7))
    return clock


async def flush(hass: HomeAssistant) -> None:
    await settle()
    await hass.async_block_till_done()
    await settle()


async def select(hass: HomeAssistant, entity_id: str, option: str) -> None:
    await hass.services.async_call(
        "select", "select_option", {"entity_id": entity_id, "option": option}, blocking=True
    )
    await flush(hass)


@pytest.fixture
def living(hass: HomeAssistant):
    """One wheel, three simulated bulbs; returns (wheel channels, light calls, room)."""
    upstream = upstream_entry(hass)
    device_id, channels = add_wheel(hass, upstream, "11", "Living wheel")
    calls = fake_lights(hass, LIVING_LIGHTS)
    return channels, calls, room("living", "Living room", device_id, LIVING_LIGHTS)


async def test_setup_creates_a_device_with_entities_per_room(hass, clock, living) -> None:
    _, _, living_room = living
    entry = await setup_entry(hass, living_room)

    assert hass.states.get("select.living_room_effect_mode").state == "off"
    assert hass.states.get("select.living_room_effect_mode").attributes["options"] == [
        "off",
        "individual",
        "group",
    ]
    assert hass.states.get("number.living_room_hue").state == "27"
    assert hass.states.get("number.living_room_saturation").state == "42"
    assert hass.states.get("number.living_room_brightness").state == "100"
    device = dr.async_get(hass).async_get_device_by_identifier((DOMAIN, "living"), entry.entry_id)
    assert device.name == "Living room"
    select = er.async_get(hass).async_get("select.living_room_effect_mode")
    assert select.config_subentry_id == "living"
    assert select.device_id == device.id
    assert hass.services.has_service(DOMAIN, "raise_restart_issue")


async def test_wheel_rotation_drives_all_lights_in_one_call(hass, clock, living) -> None:
    channels, calls, living_room = living
    await setup_entry(hass, living_room)

    fire(hass, channels[1], "rotate_down", notches=2)
    await flush(hass)

    assert len(calls) == 1
    assert calls[0].service == "turn_on"
    assert calls[0].data == {
        "entity_id": LIVING_LIGHTS,
        "brightness_pct": 90,
        "transition": 0.1,
        "color_temp_kelvin": 3600,
    }
    assert hass.states.get("number.living_room_brightness").state == "90"
    await clock.advance(0.4)
    await flush(hass)
    assert len(calls) == 1  # every bulb followed


async def test_colour_channels_and_white_reset(hass, clock, living) -> None:
    channels, calls, living_room = living
    await setup_entry(hass, living_room)

    fire(hass, channels[2], "rotate_up")
    await flush(hass)
    assert calls[-1].data["hs_color"] == [37, 42]
    fire(hass, channels[3], "rotate_down", notches=2)
    await flush(hass)
    assert calls[-1].data["hs_color"] == [37, 26]
    fire(hass, channels[3], "press")
    await flush(hass)
    assert calls[-1].data["color_temp_kelvin"] == 3600
    assert calls[-1].data["brightness_pct"] == 100


async def test_restored_and_stale_events_are_not_gestures(hass, clock, living) -> None:
    channels, calls, living_room = living
    await setup_entry(hass, living_room)

    old = (dt_util.utcnow() - timedelta(hours=1)).isoformat(timespec="milliseconds")
    hass.states.async_set(channels[1], old, {"event_type": "press"})
    await flush(hass)
    assert calls == []

    fire(hass, channels[1], "press")
    await flush(hass)
    assert len(calls) == 1
    stamp = hass.states.get(channels[1]).state
    hass.states.async_set(channels[1], STATE_UNAVAILABLE)
    hass.states.async_set(channels[1], stamp, {"event_type": "press"})
    await flush(hass)
    assert len(calls) == 1


async def test_select_runs_the_effect_and_restores(hass, clock, living) -> None:
    _, calls, living_room = living
    hass.states.async_set(
        "light.living_1",
        "on",
        {"brightness": 200, "color_temp_kelvin": 2700, "color_mode": "color_temp"},
    )
    await setup_entry(hass, living_room)

    await select(hass, "select.living_room_effect_mode", "individual")
    assert hass.states.get("select.living_room_effect_mode").state == "individual"
    assert [(c.service, c.data) for c in calls] == [
        ("turn_off", {"entity_id": [light], "transition": 1.0}) for light in LIVING_LIGHTS
    ]
    await clock.advance(2)
    await flush(hass)
    ramp = calls[3:6]
    assert [call.data["entity_id"] for call in ramp] == [[light] for light in LIVING_LIGHTS]
    assert {call.data["brightness_pct"] for call in ramp} == {100}
    await clock.advance(2)
    await flush(hass)
    assert len(calls) > 6

    count = len(calls)
    await select(hass, "select.living_room_effect_mode", "off")
    restored = {call.data["entity_id"][0]: call for call in calls[count:]}
    assert restored["light.living_1"].data == {
        "entity_id": ["light.living_1"],
        "transition": 1.0,
        "brightness": 200,
        "color_temp_kelvin": 2700,
    }
    assert restored["light.living_2"].service == "turn_off"
    await clock.advance(30)
    await flush(hass)
    assert len(calls) == count + 3


async def test_wheel_double_and_triple_press_switch_the_effect(hass, clock, living) -> None:
    channels, calls, living_room = living
    await setup_entry(hass, living_room)

    fire(hass, channels[1], "double_press", presses=2)
    await flush(hass)
    assert hass.states.get("select.living_room_effect_mode").state == "individual"
    fire(hass, channels[1], "rotate_up")
    await flush(hass)
    assert hass.states.get("number.living_room_brightness").state == "100"
    fire(hass, channels[1], "triple_press", presses=3)
    await flush(hass)
    assert hass.states.get("select.living_room_effect_mode").state == "group"
    assert sorted(c.data["entity_id"][0] for c in calls[-3:]) == LIVING_LIGHTS
    assert {c.data["transition"] for c in calls[-3:]} == {2.5}


async def test_state_survives_a_reload(hass, clock, living, hass_storage) -> None:
    channels, _, living_room = living
    entry = await setup_entry(hass, living_room)

    fire(hass, channels[2], "rotate_up", notches=3)
    await flush(hass)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await flush(hass)

    assert hass_storage["ceiling_lights.living"]["data"]["hue"] == 57
    assert hass.states.get("number.living_room_hue").state == "57"
    assert entry.runtime_data.rooms["living"].controller.state.white_mode is False


async def test_wheel_changes_are_saved_after_a_quiet_period(hass, clock, living, hass_storage):
    channels, _, living_room = living
    await setup_entry(hass, living_room)

    fire(hass, channels[1], "press")
    await flush(hass)
    from pytest_homeassistant_custom_component.common import async_fire_time_changed

    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=3))
    await flush(hass)
    assert hass_storage["ceiling_lights.living"]["data"]["intended_on"] is False


async def test_effect_resumes_after_restart(hass, clock, living, hass_storage) -> None:
    _, calls, living_room = living
    hass_storage["ceiling_lights.living"] = {
        "version": 1,
        "minor_version": 1,
        "key": "ceiling_lights.living",
        "data": {
            "hue": 27,
            "saturation": 42,
            "brightness": 100,
            "intended_on": True,
            "white_mode": True,
            "effect_mode": "group",
            "snapshot": {"light.living_1": {"state": "off"}},
        },
    }
    await setup_entry(hass, living_room)
    await flush(hass)

    assert hass.states.get("select.living_room_effect_mode").state == "group"
    assert sorted(c.data["entity_id"][0] for c in calls[:3]) == LIVING_LIGHTS
    assert {c.data["transition"] for c in calls[:3]} == {2.5}

    count = len(calls)
    await select(hass, "select.living_room_effect_mode", "off")
    restored = {call.data["entity_id"][0]: call.service for call in calls[count:]}
    # light.living_1 was captured off; the others were never captured.
    assert restored == {
        "light.living_1": "turn_off",
        "light.living_2": "turn_on",
        "light.living_3": "turn_on",
    }


async def test_unload_cancels_the_effect_loop(hass, clock, living) -> None:
    _, calls, living_room = living
    entry = await setup_entry(hass, living_room)
    await select(hass, "select.living_room_effect_mode", "individual")

    assert await hass.config_entries.async_unload(entry.entry_id)
    await flush(hass)
    assert entry.state is ConfigEntryState.NOT_LOADED
    count = len(calls)
    await clock.advance(60)
    await flush(hass)
    assert len(calls) == count


async def test_two_rooms_are_isolated(hass, clock, hass_storage) -> None:
    upstream = upstream_entry(hass)
    living_wheel, living_ch = add_wheel(hass, upstream, "11", "Living wheel")
    bedroom_wheel, bedroom_ch = add_wheel(hass, upstream, "22", "Bedroom wheel")
    calls = fake_lights(hass, LIVING_LIGHTS + BEDROOM_LIGHTS)
    entry = await setup_entry(
        hass,
        room("living", "Living room", living_wheel, LIVING_LIGHTS),
        room("bedroom", "Bedroom", bedroom_wheel, BEDROOM_LIGHTS),
    )

    await select(hass, "select.living_room_effect_mode", "individual")
    await clock.advance(5)
    await flush(hass)
    fire(hass, bedroom_ch[2], "rotate_up")
    await flush(hass)

    assert hass.states.get("select.bedroom_effect_mode").state == "off"
    assert hass.states.get("number.bedroom_hue").state == "37"
    assert hass.states.get("number.living_room_hue").state == "27"
    for call in calls:
        bulbs = set(call.data["entity_id"])
        assert bulbs <= set(LIVING_LIGHTS) or bulbs <= set(BEDROOM_LIGHTS)
    bedroom_calls = [c for c in calls if set(c.data["entity_id"]) <= set(BEDROOM_LIGHTS)]
    assert len(bedroom_calls) == 1

    fire(hass, living_ch[1], "rotate_up")  # ignored: the living room effect runs
    await flush(hass)
    assert hass.states.get("number.living_room_brightness").state == "100"

    assert await hass.config_entries.async_unload(entry.entry_id)
    assert hass_storage["ceiling_lights.living"]["data"]["effect_mode"] == "individual"
    assert hass_storage["ceiling_lights.bedroom"]["data"]["effect_mode"] == "off"
    assert hass_storage["ceiling_lights.bedroom"]["data"]["hue"] == 37


async def test_removing_a_room_restores_its_bulbs_and_forgets_it(hass, clock, hass_storage):
    upstream = upstream_entry(hass)
    living_wheel, _ = add_wheel(hass, upstream, "11", "Living wheel")
    bedroom_wheel, _ = add_wheel(hass, upstream, "22", "Bedroom wheel")
    calls = fake_lights(hass, LIVING_LIGHTS + BEDROOM_LIGHTS)
    entry = await setup_entry(
        hass,
        room("living", "Living room", living_wheel, LIVING_LIGHTS),
        room("bedroom", "Bedroom", bedroom_wheel, BEDROOM_LIGHTS),
    )
    await select(hass, "select.living_room_effect_mode", "group")
    await select(hass, "select.bedroom_effect_mode", "group")
    count = len(calls)

    assert hass.config_entries.async_remove_subentry(entry, "living")
    await flush(hass)

    restored = [c for c in calls[count:] if set(c.data["entity_id"]) <= set(LIVING_LIGHTS)]
    assert sorted(c.data["entity_id"][0] for c in restored) == LIVING_LIGHTS
    assert all(c.service == "turn_off" and c.data["transition"] == 1.0 for c in restored)
    assert "ceiling_lights.living" not in hass_storage
    assert hass.states.get("select.living_room_effect_mode") is None
    # The other room reloaded and resumed its effect.
    assert hass.states.get("select.bedroom_effect_mode").state == "group"
    count = len(calls)
    await clock.advance(7)
    await flush(hass)
    assert all(set(c.data["entity_id"]) <= set(BEDROOM_LIGHTS) for c in calls[count:])
    assert len(calls) > count


async def test_binding_conflict_issue_follows_the_wheel_integration(hass, clock) -> None:
    upstream = upstream_entry(hass, bindings=[{"node_id": "11", "channel": "1"}])
    device_id, _ = add_wheel(hass, upstream, "11", "Living wheel")
    await setup_entry(hass, room("living", "Living room", device_id, LIVING_LIGHTS))

    issues = ir.async_get(hass)
    issue = issues.async_get_issue(DOMAIN, "channel_conflict_living")
    assert issue is not None
    assert issue.translation_placeholders == {"room": "Living room", "channels": "1"}

    binding_id = next(iter(upstream.subentries))
    hass.config_entries.async_remove_subentry(upstream, binding_id)
    await flush(hass)
    assert issues.async_get_issue(DOMAIN, "channel_conflict_living") is None

    hass.config_entries.async_add_subentry(
        upstream,
        ConfigSubentry(
            data={"node_id": "11", "channel": "3"},
            subentry_type="binding",
            title="Channel 3",
            unique_id=None,
        ),
    )
    await flush(hass)
    issue = issues.async_get_issue(DOMAIN, "channel_conflict_living")
    assert issue.translation_placeholders["channels"] == "3"


async def test_missing_channel_raises_issue_but_others_work(hass, clock) -> None:
    upstream = upstream_entry(hass)
    device_id, channels = add_wheel(hass, upstream, "11", "Living wheel", channels=(1, 2))
    calls = fake_lights(hass, LIVING_LIGHTS)
    await setup_entry(hass, room("living", "Living room", device_id, LIVING_LIGHTS))

    issue = ir.async_get(hass).async_get_issue(DOMAIN, "wheel_missing_living")
    assert issue.translation_placeholders == {"room": "Living room", "channels": "3"}
    fire(hass, channels[1], "press")
    await flush(hass)
    assert calls[-1].service == "turn_off"


async def test_renamed_light_is_followed(hass, clock) -> None:
    upstream = upstream_entry(hass)
    device_id, channels = add_wheel(hass, upstream, "11", "Living wheel")
    registry = er.async_get(hass)
    light = registry.async_get_or_create("light", "test", "lamp", suggested_object_id="lamp")
    registry.async_update_entity(light.entity_id, new_entity_id="light.renamed_lamp")
    calls = fake_lights(hass, ["light.renamed_lamp"])
    await setup_entry(hass, room("living", "Living room", device_id, [light.id]))

    fire(hass, channels[1], "press")
    await flush(hass)
    assert calls[-1].data["entity_id"] == ["light.renamed_lamp"]


async def test_number_entities_set_the_profile(hass, clock, living) -> None:
    _, calls, living_room = living
    await setup_entry(hass, living_room)

    await hass.services.async_call(
        "number", "set_value", {"entity_id": "number.living_room_hue", "value": 120}, blocking=True
    )
    await flush(hass)
    assert calls[-1].data["hs_color"] == [120, 42]
    await hass.services.async_call(
        "number",
        "set_value",
        {"entity_id": "number.living_room_brightness", "value": 0},
        blocking=True,
    )
    await flush(hass)
    assert calls[-1].service == "turn_off"
