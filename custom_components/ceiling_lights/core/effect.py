"""Ambient colour effect steps: pure, driven by an injected random source."""

from __future__ import annotations

import random
from collections.abc import Sequence
from dataclasses import dataclass

# Weighted: red and green twice as likely as blue and warm gold.
PALETTE: tuple[tuple[float, float], ...] = (
    (0, 100),
    (0, 100),
    (120, 100),
    (120, 100),
    (240, 100),
    (45, 100),
)

INTRO_TRANSITION = 1.0
INDIVIDUAL_TRANSITION = 1.2
INDIVIDUAL_BRIGHTNESS = (35, 100)
INDIVIDUAL_WAIT_MS = (700, 1800)
GROUP_TRANSITION = 2.5
GROUP_BRIGHTNESS = (50, 100)
GROUP_WAIT_S = (4, 7)


@dataclass(frozen=True)
class EffectStep:
    """Colour some bulbs, then wait before the next step."""

    bulbs: tuple[str, ...]
    hs_color: tuple[float, float]
    brightness_pct: int
    transition: float
    wait: float


def individual_intro(rng: random.Random, bulbs: Sequence[str]) -> list[EffectStep]:
    """Every bulb once, in shuffled order, with no wait in between."""
    order = list(bulbs)
    rng.shuffle(order)
    return [
        EffectStep(
            bulbs=(bulb,),
            hs_color=rng.choice(PALETTE),
            brightness_pct=rng.randint(*INDIVIDUAL_BRIGHTNESS),
            transition=INTRO_TRANSITION,
            wait=0,
        )
        for bulb in order
    ]


def individual_step(rng: random.Random, bulbs: Sequence[str], last: str | None) -> EffectStep:
    """One random bulb, never the previous one unless it is the only bulb."""
    candidates = [bulb for bulb in bulbs if bulb != last] or list(bulbs)
    bulb = rng.choice(candidates)
    hs_color = rng.choice(PALETTE)
    brightness = rng.randint(*INDIVIDUAL_BRIGHTNESS)
    wait_ms = rng.randint(*INDIVIDUAL_WAIT_MS)
    return EffectStep(
        bulbs=(bulb,),
        hs_color=hs_color,
        brightness_pct=brightness,
        transition=INDIVIDUAL_TRANSITION,
        wait=wait_ms / 1000,
    )


def group_step(rng: random.Random, bulbs: Sequence[str]) -> EffectStep:
    """All bulbs together in one colour."""
    hs_color = rng.choice(PALETTE)
    brightness = rng.randint(*GROUP_BRIGHTNESS)
    wait_s = rng.randint(*GROUP_WAIT_S)
    return EffectStep(
        bulbs=tuple(bulbs),
        hs_color=hs_color,
        brightness_pct=brightness,
        transition=GROUP_TRANSITION,
        wait=float(wait_s),
    )
