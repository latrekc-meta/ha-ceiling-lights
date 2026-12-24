"""Wheel rules, output, verification and persistence of a room profile."""

from __future__ import annotations

from dataclasses import replace

import pytest

from custom_components.ceiling_lights.core.profile import (
    BulbState,
    EffectMode,
    Gesture,
    Options,
    Output,
    ProfileState,
    apply_gesture,
    bulb_matches,
    desired_output,
    fallback_call,
    mismatched,
    next_effect_mode,
    output_call,
    restore_call,
    set_value,
    state_from_dict,
    state_to_dict,
)

OPTIONS = Options()
DEFAULT = ProfileState()
COLOUR = replace(DEFAULT, white_mode=False, hue=200, saturation=60)


def gesture(channel: int, kind: str, notches: int = 1) -> Gesture:
    return Gesture(channel=channel, kind=kind, notches=notches)


# Channel 1: brightness ------------------------------------------------------


def test_scroll_up_adds_step_per_notch_and_clamps_at_100() -> None:
    state = replace(DEFAULT, brightness=50)
    assert apply_gesture(state, gesture(1, "rotate_up", 3), OPTIONS).brightness == 65
    assert apply_gesture(state, gesture(1, "rotate_up", 20), OPTIONS).brightness == 100


def test_scroll_down_stops_at_the_floor_and_never_switches_off() -> None:
    state = replace(DEFAULT, brightness=12)
    after = apply_gesture(state, gesture(1, "rotate_down", 8), OPTIONS)
    assert after.brightness == 5
    assert after.intended_on is True
    after = apply_gesture(after, gesture(1, "rotate_down", 8), OPTIONS)
    assert after.brightness == 5


def test_scroll_down_floor_is_configurable() -> None:
    options = Options(brightness_floor=20)
    after = apply_gesture(replace(DEFAULT, brightness=30), gesture(1, "rotate_down", 5), options)
    assert after.brightness == 20


@pytest.mark.parametrize("kind", ["rotate_up", "rotate_down"])
def test_scrolling_either_way_from_off_turns_on(kind: str) -> None:
    state = replace(DEFAULT, intended_on=False, brightness=40)
    after = apply_gesture(state, gesture(1, kind), OPTIONS)
    assert after.intended_on is True


def test_press_toggles_intended_on() -> None:
    off = apply_gesture(DEFAULT, gesture(1, "press"), OPTIONS)
    assert off.intended_on is False
    assert off.brightness == 100
    on = apply_gesture(off, gesture(1, "press"), OPTIONS)
    assert on.intended_on is True


def test_press_on_with_zero_brightness_restores_full_brightness() -> None:
    state = replace(DEFAULT, intended_on=False, brightness=0)
    after = apply_gesture(state, gesture(1, "press"), OPTIONS)
    assert after.intended_on is True
    assert after.brightness == 100


def test_press_off_keeps_brightness() -> None:
    after = apply_gesture(replace(DEFAULT, brightness=35), gesture(1, "press"), OPTIONS)
    assert after.intended_on is False
    assert after.brightness == 35


def test_brightness_gestures_keep_white_mode_and_colour() -> None:
    after = apply_gesture(COLOUR, gesture(1, "rotate_up"), OPTIONS)
    assert (after.white_mode, after.hue, after.saturation) == (False, 200, 60)


# Channel 2: hue --------------------------------------------------------------


def test_hue_wraps_both_ways() -> None:
    state = replace(COLOUR, hue=350)
    assert apply_gesture(state, gesture(2, "rotate_up", 2), OPTIONS).hue == 10
    state = replace(COLOUR, hue=5)
    assert apply_gesture(state, gesture(2, "rotate_down"), OPTIONS).hue == 355


def test_hue_from_white_with_low_saturation_boosts_saturation() -> None:
    state = replace(DEFAULT, saturation=10)
    after = apply_gesture(state, gesture(2, "rotate_up"), OPTIONS)
    assert after.saturation == 70
    assert after.white_mode is False
    assert after.hue == 37


def test_hue_from_white_keeps_saturation_of_20_or_more() -> None:
    after = apply_gesture(replace(DEFAULT, saturation=20), gesture(2, "rotate_up"), OPTIONS)
    assert after.saturation == 20


def test_hue_in_colour_mode_never_boosts() -> None:
    after = apply_gesture(replace(COLOUR, saturation=5), gesture(2, "rotate_up"), OPTIONS)
    assert after.saturation == 5


def test_hue_turns_on_and_fixes_zero_brightness() -> None:
    state = replace(COLOUR, intended_on=False, brightness=0)
    after = apply_gesture(state, gesture(2, "rotate_down"), OPTIONS)
    assert after.intended_on is True
    assert after.brightness == 100


def test_hue_keeps_nonzero_brightness() -> None:
    after = apply_gesture(replace(COLOUR, brightness=30), gesture(2, "rotate_up"), OPTIONS)
    assert after.brightness == 30


# Channel 3: saturation -------------------------------------------------------


def test_saturation_up_from_white_starts_at_30() -> None:
    after = apply_gesture(replace(DEFAULT, saturation=0), gesture(3, "rotate_up"), OPTIONS)
    assert after.saturation == 30
    assert after.white_mode is False


def test_saturation_up_from_colour_has_no_floor() -> None:
    after = apply_gesture(replace(COLOUR, saturation=0), gesture(3, "rotate_up"), OPTIONS)
    assert after.saturation == 8


def test_saturation_down_from_white_clamps_at_zero() -> None:
    after = apply_gesture(replace(DEFAULT, saturation=10), gesture(3, "rotate_down", 4), OPTIONS)
    assert after.saturation == 0
    assert after.white_mode is False


def test_saturation_clamps_at_100() -> None:
    after = apply_gesture(replace(COLOUR, saturation=95), gesture(3, "rotate_up", 3), OPTIONS)
    assert after.saturation == 100


def test_saturation_turns_on_and_fixes_zero_brightness() -> None:
    state = replace(COLOUR, intended_on=False, brightness=0)
    after = apply_gesture(state, gesture(3, "rotate_up"), OPTIONS)
    assert (after.intended_on, after.brightness) == (True, 100)


# White reset -------------------------------------------------------------------


@pytest.mark.parametrize("channel", [2, 3])
def test_press_on_hue_or_saturation_resets_to_white(channel: int) -> None:
    state = replace(COLOUR, intended_on=False, brightness=20)
    after = apply_gesture(state, gesture(channel, "press"), OPTIONS)
    assert after.white_mode is True
    assert after.brightness == 100
    assert after.intended_on is True
    assert (after.hue, after.saturation) == (200, 60)
    assert desired_output(after, OPTIONS) == Output(on=True, brightness_pct=100, kelvin=3600)


def test_white_reset_uses_configured_kelvin() -> None:
    after = apply_gesture(COLOUR, gesture(2, "press"), OPTIONS)
    assert desired_output(after, Options(white_kelvin=2700)).kelvin == 2700


@pytest.mark.parametrize(
    "g",
    [
        gesture(1, "hold"),
        gesture(1, "release"),
        gesture(2, "double_press"),
        gesture(3, "triple_press"),
        gesture(4, "rotate_up"),
    ],
)
def test_other_gestures_do_nothing(g: Gesture) -> None:
    assert apply_gesture(DEFAULT, g, OPTIONS) is None


# Number entities ----------------------------------------------------------------


def test_set_brightness_zero_switches_off() -> None:
    after = set_value(DEFAULT, "brightness", 0)
    assert (after.brightness, after.intended_on) == (0, False)


def test_set_hue_leaves_white_like_the_wheel() -> None:
    after = set_value(replace(DEFAULT, saturation=0), "hue", 400)
    assert (after.hue, after.saturation, after.white_mode) == (40, 70, False)


def test_set_saturation_clamps() -> None:
    assert set_value(COLOUR, "saturation", 150).saturation == 100


# Effect mode ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("current", "presses", "expected"),
    [
        (EffectMode.OFF, 2, EffectMode.INDIVIDUAL),
        (EffectMode.INDIVIDUAL, 2, EffectMode.OFF),
        (EffectMode.GROUP, 2, EffectMode.OFF),
        (EffectMode.INDIVIDUAL, 3, EffectMode.GROUP),
        (EffectMode.OFF, 3, EffectMode.INDIVIDUAL),
        (EffectMode.GROUP, 3, EffectMode.INDIVIDUAL),
    ],
)
def test_effect_mode_transition_table(current, presses, expected) -> None:
    assert next_effect_mode(current, presses) == expected


# Output ------------------------------------------------------------------------------


def test_output_off() -> None:
    state = replace(DEFAULT, intended_on=False)
    assert desired_output(state, OPTIONS) == Output(on=False)
    assert output_call(Output(on=False), 0.1) == ("turn_off", {"transition": 0.1})


def test_output_white_and_colour_calls() -> None:
    assert output_call(desired_output(DEFAULT, OPTIONS), 0.1) == (
        "turn_on",
        {"brightness_pct": 100, "transition": 0.1, "color_temp_kelvin": 3600},
    )
    assert output_call(desired_output(replace(COLOUR, brightness=40), OPTIONS), 0.3) == (
        "turn_on",
        {"brightness_pct": 40, "transition": 0.3, "hs_color": [200, 60]},
    )


# Verification ------------------------------------------------------------------------


WHITE = Output(on=True, brightness_pct=50, kelvin=3600)
HS = Output(on=True, brightness_pct=50, hs_color=(358, 60))


@pytest.mark.parametrize(
    ("output", "bulb", "matches"),
    [
        (Output(on=False), BulbState("off"), True),
        (Output(on=False), BulbState("on", 255), False),
        (Output(on=False), BulbState("unavailable"), False),
        (Output(on=False), None, False),
        (WHITE, BulbState("on", 128, None, 3640, "color_temp"), True),
        (WHITE, BulbState("on", 128, None, 3660, "color_temp"), False),
        (WHITE, BulbState("on", 135, None, 3600, "color_temp"), True),  # 52.9 %
        (WHITE, BulbState("on", 136, None, 3600, "color_temp"), False),  # 53.3 %
        (WHITE, BulbState("on", 128, (30, 40), 3600, "hs"), False),
        (WHITE, BulbState("on", 128, None, None, "color_temp"), False),
        (WHITE, BulbState("off"), False),
        (HS, BulbState("on", 128, (1, 62), None, "hs"), True),  # wraps through 0
        (HS, BulbState("on", 128, (2, 60), None, "hs"), False),
        (HS, BulbState("on", 128, (358, 64), None, "hs"), False),
        (HS, BulbState("on", 128, None, 3600, "color_temp"), False),
        (HS, BulbState("unavailable"), False),
    ],
)
def test_bulb_match_tolerances(output, bulb, matches) -> None:
    assert bulb_matches(output, bulb) is matches


def test_mismatched_keeps_configured_order() -> None:
    readings = {
        "light.a": BulbState("on", 128, None, 3600, "color_temp"),
        "light.b": BulbState("off"),
        "light.c": None,
    }
    assert mismatched(WHITE, ["light.c", "light.a", "light.b"], readings) == ["light.c", "light.b"]


# Restore --------------------------------------------------------------------------------


def test_restore_calls_per_captured_state() -> None:
    assert restore_call(BulbState("off"), 3600) == ("turn_off", {"transition": 1.0})
    assert restore_call(BulbState("on", 200, (30, 50), 2700, "color_temp"), 3600) == (
        "turn_on",
        {"transition": 1.0, "brightness": 200, "color_temp_kelvin": 2700},
    )
    assert restore_call(BulbState("on", 90, (120, 80), None, "xy"), 3600) == (
        "turn_on",
        {"transition": 1.0, "brightness": 90, "hs_color": [120, 80]},
    )


@pytest.mark.parametrize("snapshot", [None, BulbState("unavailable"), BulbState("unknown")])
def test_restore_without_usable_capture_falls_back_to_white(snapshot) -> None:
    expected = (
        "turn_on",
        {"color_temp_kelvin": 3600, "brightness_pct": 100, "transition": 1.0},
    )
    assert restore_call(snapshot, 3600) == expected
    assert fallback_call(3600) == expected


# Persistence ------------------------------------------------------------------------------


def test_persistence_round_trip() -> None:
    state = ProfileState(
        hue=123.5,
        saturation=33,
        brightness=45,
        intended_on=False,
        white_mode=False,
        effect_mode=EffectMode.GROUP,
        snapshot={
            "light.a": BulbState("on", 200, (30.0, 50.0), None, "hs"),
            "light.b": BulbState("off"),
            "light.c": None,
        },
    )
    assert state_from_dict(state_to_dict(state)) == state


def test_defaults_match_the_spec() -> None:
    assert state_from_dict(None) == ProfileState(
        hue=27,
        saturation=42,
        brightness=100,
        intended_on=True,
        white_mode=True,
        effect_mode=EffectMode.OFF,
        snapshot=None,
    )
    assert Options() == Options(5, 10, 8, 5, 3600, 0.1, 0.4)


def test_corrupt_storage_falls_back_per_field() -> None:
    state = state_from_dict(
        {
            "hue": "nonsense",
            "saturation": 500,
            "brightness": 50,
            "intended_on": "yes",
            "effect_mode": "disco",
            "snapshot": {"light.a": {"state": 3}},
        }
    )
    assert state.hue == 27
    assert state.saturation == 100
    assert state.brightness == 50
    assert state.intended_on is True
    assert state.effect_mode == EffectMode.OFF
    assert state.snapshot == {"light.a": None}


def test_options_from_mapping_ignores_bad_values() -> None:
    options = Options.from_mapping({"hue_step": "15", "white_kelvin": 2700.0, "transition": None})
    assert options.hue_step == 15
    assert options.white_kelvin == 2700
    assert options.transition == 0.1
