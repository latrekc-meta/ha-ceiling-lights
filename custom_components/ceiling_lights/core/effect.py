"""Ambient colour effect phases: pure, driven by an injected random source.

An effect is a sequence of phases. Each phase sends its light calls
together, then waits before the next phase.
"""

from __future__ import annotations

import random
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

# Weighted: red and green twice as likely as blue and warm gold.
PALETTE: tuple[tuple[float, float], ...] = (
    (0, 100),
    (0, 100),
    (120, 100),
    (120, 100),
    (240, 100),
    (45, 100),
)

# Individual: every bulb its own colour, on -> flicker -> dim to dark, repeated.
START_TRANSITION = 1.0
DARK_HOLD = 1.0
RAMP_TRANSITION = 1.0
RAMP_BRIGHTNESS = 100
FLICKER_TIME = 5.0
# Each bulb changes brightness every FLICKER_PERIOD seconds on its own
# schedule, alternating dim and bright. The schedules are evenly offset so
# no two commands go out together; Thread bulbs drop bursts of commands.
FLICKER_PERIOD = 2.0
FLICKER_DIM = (30, 50)
FLICKER_BRIGHT = (80, 100)
FLICKER_TRANSITION = 1.5
DIM_TRANSITION = 5.0

# Group: all bulbs together in one colour.
GROUP_TRANSITION = 2.5
GROUP_BRIGHTNESS = (50, 100)
GROUP_WAIT_S = (4, 7)


@dataclass(frozen=True)
class EffectCall:
    """One light service call."""

    service: str
    bulbs: tuple[str, ...]
    data: Mapping[str, Any]


@dataclass(frozen=True)
class EffectPhase:
    """Calls sent together, then a wait before the next phase."""

    calls: tuple[EffectCall, ...]
    wait: float


def _on(bulb: str, hs_color: tuple[float, float], brightness: int, transition: float) -> EffectCall:
    return EffectCall(
        "turn_on",
        (bulb,),
        {"hs_color": list(hs_color), "brightness_pct": brightness, "transition": transition},
    )


def _off(bulbs: Sequence[str], transition: float, wait: float) -> EffectPhase:
    return EffectPhase((EffectCall("turn_off", tuple(bulbs), {"transition": transition}),), wait)


def neighbour_colours(rng: random.Random, bulbs: Sequence[str]) -> list[tuple[float, float]]:
    """A palette colour per bulb; neighbours in the lights list never share one."""
    colours: list[tuple[float, float]] = []
    previous: tuple[float, float] | None = None
    for _ in bulbs:
        colour = rng.choice([c for c in PALETTE if c != previous])
        colours.append(colour)
        previous = colour
    return colours


def individual_start(bulbs: Sequence[str]) -> list[EffectPhase]:
    """Before the first cycle: fade whatever is on to dark."""
    return [_off(bulbs, START_TRANSITION, START_TRANSITION + DARK_HOLD)]


def individual_cycle(rng: random.Random, bulbs: Sequence[str]) -> list[EffectPhase]:
    """New colours, a quick ramp up, staggered dim/bright changes, then a slow dim."""
    colours = neighbour_colours(rng, bulbs)
    phases = [
        EffectPhase(
            tuple(
                _on(bulb, colour, RAMP_BRIGHTNESS, RAMP_TRANSITION)
                for bulb, colour in zip(bulbs, colours, strict=True)
            ),
            RAMP_TRANSITION,
        )
    ]
    phases.extend(_flicker(rng, bulbs, colours))
    phases.append(_off(bulbs, DIM_TRANSITION, DIM_TRANSITION + DARK_HOLD))
    return phases


def _flicker(
    rng: random.Random, bulbs: Sequence[str], colours: Sequence[tuple[float, float]]
) -> list[EffectPhase]:
    """Every bulb alternates dim and bright, each on its own offset schedule."""
    slots = list(range(len(bulbs)))
    rng.shuffle(slots)
    events: list[tuple[float, int, bool]] = []
    for index, slot in enumerate(slots):
        at, dim = slot * FLICKER_PERIOD / len(bulbs), True
        while at < FLICKER_TIME:
            events.append((at, index, dim))
            at, dim = at + FLICKER_PERIOD, not dim
    events.sort()
    phases = []
    for (at, index, dim), following in zip(events, [*events[1:], None], strict=True):
        brightness = rng.randint(*(FLICKER_DIM if dim else FLICKER_BRIGHT))
        call = _on(bulbs[index], colours[index], brightness, FLICKER_TRANSITION)
        until = FLICKER_TIME if following is None else following[0]
        phases.append(EffectPhase((call,), until - at))
    return phases


def group_phase(rng: random.Random, bulbs: Sequence[str]) -> EffectPhase:
    """All bulbs together in one colour."""
    hs_color = rng.choice(PALETTE)
    brightness = rng.randint(*GROUP_BRIGHTNESS)
    wait_s = rng.randint(*GROUP_WAIT_S)
    call = EffectCall(
        "turn_on",
        tuple(bulbs),
        {"hs_color": list(hs_color), "brightness_pct": brightness, "transition": GROUP_TRANSITION},
    )
    return EffectPhase((call,), float(wait_s))
