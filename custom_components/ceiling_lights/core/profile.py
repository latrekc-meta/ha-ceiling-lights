"""Room colour profile rules: pure functions, no Home Assistant.

Channel roles are fixed: 1 = brightness, 2 = hue, 3 = saturation. Every rule
here mirrors the wheel automations this integration replaces, so a gesture
changes exactly the same values as before.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, fields, replace
from enum import StrEnum
from typing import Any

CHANNEL_BRIGHTNESS = 1
CHANNEL_HUE = 2
CHANNEL_SATURATION = 3
CHANNELS = (CHANNEL_BRIGHTNESS, CHANNEL_HUE, CHANNEL_SATURATION)

ROTATE_UP = "rotate_up"
ROTATE_DOWN = "rotate_down"
PRESS = "press"
DOUBLE_PRESS = "double_press"
TRIPLE_PRESS = "triple_press"
GESTURE_KINDS = (ROTATE_UP, ROTATE_DOWN, PRESS, DOUBLE_PRESS, TRIPLE_PRESS)

# Leaving white mode with a washed-out saturation jumps to a visible colour.
WHITE_SATURATION_THRESHOLD = 20
WHITE_SATURATION_BOOST = 70
# Scrolling saturation up from white starts at a visible colour.
WHITE_SATURATION_FLOOR = 30

BRIGHTNESS_TOLERANCE = 3
KELVIN_TOLERANCE = 50
HUE_TOLERANCE = 3
SATURATION_TOLERANCE = 3

RESTORE_TRANSITION = 1.0

COLOR_MODE_COLOR_TEMP = "color_temp"
STATE_ON = "on"
STATE_OFF = "off"


class EffectMode(StrEnum):
    """Ambient colour effect ("Christmas mode")."""

    OFF = "off"
    INDIVIDUAL = "individual"
    GROUP = "group"


@dataclass(frozen=True)
class Gesture:
    """One decoded wheel action on one channel."""

    channel: int
    kind: str
    notches: int = 1


@dataclass(frozen=True)
class Options:
    """Per-profile tuning; field names match the stored sub-entry keys."""

    brightness_step: float = 5
    hue_step: float = 10
    saturation_step: float = 8
    brightness_floor: float = 5
    white_kelvin: int = 3600
    transition: float = 0.1
    verify_delay: float = 0.4

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any]) -> Options:
        defaults = cls()
        values = {}
        for item in fields(cls):
            raw = data.get(item.name, getattr(defaults, item.name))
            kind = int if item.name == "white_kelvin" else float
            try:
                values[item.name] = kind(raw)
            except (TypeError, ValueError):
                values[item.name] = getattr(defaults, item.name)
        return cls(**values)


@dataclass(frozen=True)
class BulbState:
    """What a bulb reports, or what was captured before an effect."""

    state: str
    brightness: int | None = None
    hs_color: tuple[float, float] | None = None
    color_temp_kelvin: int | None = None
    color_mode: str | None = None


@dataclass(frozen=True)
class ProfileState:
    """Everything a room profile remembers across restarts."""

    hue: float = 27
    saturation: float = 42
    brightness: float = 100
    intended_on: bool = True
    white_mode: bool = True
    effect_mode: EffectMode = EffectMode.OFF
    snapshot: Mapping[str, BulbState | None] | None = None


@dataclass(frozen=True)
class Output:
    """The light command a profile state asks for."""

    on: bool
    brightness_pct: float = 100
    kelvin: int | None = None
    hs_color: tuple[float, float] | None = None


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _lit(state: ProfileState, **changes: Any) -> ProfileState:
    """A colour gesture always ends up on, never at zero brightness."""
    brightness = changes.pop("brightness", state.brightness)
    return replace(
        state,
        white_mode=False,
        intended_on=True,
        brightness=100 if brightness <= 0 else brightness,
        **changes,
    )


def apply_gesture(state: ProfileState, gesture: Gesture, options: Options) -> ProfileState | None:
    """The state after a wheel gesture, or None when the gesture does nothing.

    Effect toggles (channel 1 double/triple press) are not handled here; see
    `next_effect_mode`.
    """
    channel, kind, notches = gesture.channel, gesture.kind, max(1, gesture.notches)
    if channel == CHANNEL_BRIGHTNESS:
        if kind == ROTATE_UP:
            brightness = _clamp(state.brightness + options.brightness_step * notches, 0, 100)
        elif kind == ROTATE_DOWN:
            brightness = _clamp(
                state.brightness - options.brightness_step * notches,
                options.brightness_floor,
                100,
            )
        elif kind == PRESS:
            turning_on = not state.intended_on
            brightness = 100 if turning_on and state.brightness <= 0 else state.brightness
            return replace(state, intended_on=turning_on, brightness=brightness)
        else:
            return None
        return replace(state, brightness=brightness, intended_on=brightness > 0)

    if channel not in (CHANNEL_HUE, CHANNEL_SATURATION):
        return None
    if kind == PRESS:
        return white_reset(state)
    if kind not in (ROTATE_UP, ROTATE_DOWN):
        return None
    sign = 1 if kind == ROTATE_UP else -1

    if channel == CHANNEL_HUE:
        hue = (state.hue + sign * options.hue_step * notches) % 360
        saturation = state.saturation
        if state.white_mode and saturation < WHITE_SATURATION_THRESHOLD:
            saturation = WHITE_SATURATION_BOOST
        return _lit(state, hue=hue, saturation=saturation)

    floor = WHITE_SATURATION_FLOOR if kind == ROTATE_UP and state.white_mode else 0
    saturation = _clamp(state.saturation + sign * options.saturation_step * notches, floor, 100)
    return _lit(state, saturation=saturation)


def white_reset(state: ProfileState) -> ProfileState:
    """Channel 2 or 3 press: back to full-brightness white."""
    return replace(state, white_mode=True, brightness=100, intended_on=True)


def set_value(state: ProfileState, key: str, value: float) -> ProfileState:
    """Set hue, saturation or brightness directly (number entities).

    Hue and saturation behave like their wheel channel landing on the value;
    brightness switches off at 0 like scrolling channel 1 to 0.
    """
    if key == "brightness":
        brightness = _clamp(value, 0, 100)
        return replace(state, brightness=brightness, intended_on=brightness > 0)
    if key == "hue":
        saturation = state.saturation
        if state.white_mode and saturation < WHITE_SATURATION_THRESHOLD:
            saturation = WHITE_SATURATION_BOOST
        return _lit(state, hue=value % 360, saturation=saturation)
    if key == "saturation":
        return _lit(state, saturation=_clamp(value, 0, 100))
    raise ValueError(f"unknown value {key}")


def next_effect_mode(current: EffectMode, presses: int) -> EffectMode:
    """Channel 1 double press toggles the effect; triple press switches style."""
    if presses == 2:
        return EffectMode.INDIVIDUAL if current == EffectMode.OFF else EffectMode.OFF
    if current == EffectMode.INDIVIDUAL:
        return EffectMode.GROUP
    return EffectMode.INDIVIDUAL


def desired_output(state: ProfileState, options: Options) -> Output:
    if not state.intended_on:
        return Output(on=False)
    brightness = state.brightness if state.brightness > 0 else 100
    if state.white_mode:
        return Output(on=True, brightness_pct=brightness, kelvin=options.white_kelvin)
    return Output(on=True, brightness_pct=brightness, hs_color=(state.hue, state.saturation))


def output_call(output: Output, transition: float) -> tuple[str, dict[str, Any]]:
    """The light service and data for an output."""
    if not output.on:
        return "turn_off", {"transition": transition}
    data: dict[str, Any] = {"brightness_pct": output.brightness_pct, "transition": transition}
    if output.kelvin is not None:
        data["color_temp_kelvin"] = output.kelvin
    else:
        data["hs_color"] = list(output.hs_color or (0, 0))
    return "turn_on", data


def bulb_matches(output: Output, bulb: BulbState | None) -> bool:
    if bulb is None:
        return False
    if not output.on:
        return bulb.state == STATE_OFF
    if bulb.state != STATE_ON:
        return False
    brightness_pct = (bulb.brightness or 0) / 2.55
    if abs(brightness_pct - output.brightness_pct) > BRIGHTNESS_TOLERANCE:
        return False
    if output.kelvin is not None:
        return (
            bulb.color_mode == COLOR_MODE_COLOR_TEMP
            and bulb.color_temp_kelvin is not None
            and abs(bulb.color_temp_kelvin - output.kelvin) <= KELVIN_TOLERANCE
        )
    if bulb.hs_color is None or output.hs_color is None:
        return False
    hue_error = abs(((bulb.hs_color[0] - output.hs_color[0] + 540) % 360) - 180)
    saturation_error = abs(bulb.hs_color[1] - output.hs_color[1])
    return hue_error <= HUE_TOLERANCE and saturation_error <= SATURATION_TOLERANCE


def mismatched(
    output: Output, bulbs: Sequence[str], readings: Mapping[str, BulbState | None]
) -> list[str]:
    """Bulbs, in configured order, that do not show the output."""
    return [bulb for bulb in bulbs if not bulb_matches(output, readings.get(bulb))]


def restore_call(snapshot: BulbState | None, white_kelvin: int) -> tuple[str, dict[str, Any]]:
    """The light service that puts one bulb back as it was before the effect.

    A bulb with nothing usable captured falls back to full-brightness white.
    """
    if snapshot is None or snapshot.state not in (STATE_ON, STATE_OFF):
        return "turn_on", {
            "color_temp_kelvin": white_kelvin,
            "brightness_pct": 100,
            "transition": RESTORE_TRANSITION,
        }
    if snapshot.state == STATE_OFF:
        return "turn_off", {"transition": RESTORE_TRANSITION}
    data: dict[str, Any] = {"transition": RESTORE_TRANSITION}
    if snapshot.brightness is not None:
        data["brightness"] = snapshot.brightness
    if snapshot.color_mode == COLOR_MODE_COLOR_TEMP and snapshot.color_temp_kelvin is not None:
        data["color_temp_kelvin"] = snapshot.color_temp_kelvin
    elif snapshot.hs_color is not None:
        data["hs_color"] = list(snapshot.hs_color)
    return "turn_on", data


def fallback_call(white_kelvin: int) -> tuple[str, dict[str, Any]]:
    """Switching the effect off with no snapshot at all: white for every bulb."""
    return restore_call(None, white_kelvin)


# Persistence ---------------------------------------------------------------


def _bulb_to_dict(bulb: BulbState | None) -> dict[str, Any] | None:
    if bulb is None:
        return None
    data = asdict(bulb)
    if bulb.hs_color is not None:
        data["hs_color"] = list(bulb.hs_color)
    return data


def _bulb_from_dict(data: Any) -> BulbState | None:
    if not isinstance(data, Mapping) or not isinstance(data.get("state"), str):
        return None
    hs = data.get("hs_color")
    try:
        hs_color = (float(hs[0]), float(hs[1])) if hs is not None else None
    except (TypeError, ValueError, IndexError):
        hs_color = None
    return BulbState(
        state=data["state"],
        brightness=_optional_int(data.get("brightness")),
        hs_color=hs_color,
        color_temp_kelvin=_optional_int(data.get("color_temp_kelvin")),
        color_mode=data.get("color_mode") if isinstance(data.get("color_mode"), str) else None,
    )


def _optional_int(value: Any) -> int | None:
    try:
        return None if value is None else int(value)
    except (TypeError, ValueError):
        return None


def state_to_dict(state: ProfileState) -> dict[str, Any]:
    return {
        "hue": state.hue,
        "saturation": state.saturation,
        "brightness": state.brightness,
        "intended_on": state.intended_on,
        "white_mode": state.white_mode,
        "effect_mode": state.effect_mode.value,
        "snapshot": (
            None
            if state.snapshot is None
            else {bulb: _bulb_to_dict(value) for bulb, value in state.snapshot.items()}
        ),
    }


def state_from_dict(data: Any) -> ProfileState:
    """Stored data back to a state; anything unreadable keeps its default."""
    default = ProfileState()
    if not isinstance(data, Mapping):
        return default

    def number(key: str, low: float, high: float) -> float:
        try:
            return _clamp(float(data[key]), low, high)
        except (KeyError, TypeError, ValueError):
            return getattr(default, key)

    def flag(key: str) -> bool:
        value = data.get(key)
        return value if isinstance(value, bool) else getattr(default, key)

    try:
        effect_mode = EffectMode(data.get("effect_mode", EffectMode.OFF))
    except ValueError:
        effect_mode = EffectMode.OFF
    raw_snapshot = data.get("snapshot")
    snapshot = (
        {str(bulb): _bulb_from_dict(value) for bulb, value in raw_snapshot.items()}
        if isinstance(raw_snapshot, Mapping)
        else None
    )
    return ProfileState(
        hue=number("hue", 0, 360) % 360,
        saturation=number("saturation", 0, 100),
        brightness=number("brightness", 0, 100),
        intended_on=flag("intended_on"),
        white_mode=flag("white_mode"),
        effect_mode=effect_mode,
        snapshot=snapshot,
    )
