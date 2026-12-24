"""Colour effect steps with a seeded random source."""

from __future__ import annotations

import random

from custom_components.ceiling_lights.core.effect import (
    PALETTE,
    group_step,
    individual_intro,
    individual_step,
)

BULBS = [f"light.bulb_{n}" for n in range(1, 11)]


def test_palette_is_weighted_red_and_green() -> None:
    assert sorted(PALETTE) == [(0, 100), (0, 100), (45, 100), (120, 100), (120, 100), (240, 100)]


def test_intro_sets_every_bulb_once_in_shuffled_order() -> None:
    steps = individual_intro(random.Random(3), BULBS)
    order = [step.bulbs[0] for step in steps]
    assert sorted(order) == sorted(BULBS)
    assert order != BULBS
    for step in steps:
        assert step.hs_color in PALETTE
        assert 35 <= step.brightness_pct <= 100
        assert step.transition == 1.0
        assert step.wait == 0


def test_individual_never_repeats_a_bulb_back_to_back() -> None:
    rng = random.Random(7)
    last = None
    seen = set()
    for _ in range(500):
        step = individual_step(rng, BULBS, last)
        assert step.bulbs[0] != last
        assert step.hs_color in PALETTE
        assert 35 <= step.brightness_pct <= 100
        assert step.transition == 1.2
        assert 0.7 <= step.wait <= 1.8
        last = step.bulbs[0]
        seen.add(last)
    assert seen == set(BULBS)


def test_individual_with_one_bulb_reuses_it() -> None:
    step = individual_step(random.Random(1), ["light.only"], "light.only")
    assert step.bulbs == ("light.only",)


def test_group_colours_all_bulbs_together() -> None:
    rng = random.Random(11)
    waits = set()
    for _ in range(200):
        step = group_step(rng, BULBS)
        assert step.bulbs == tuple(BULBS)
        assert step.hs_color in PALETTE
        assert 50 <= step.brightness_pct <= 100
        assert step.transition == 2.5
        waits.add(step.wait)
    assert waits == {4.0, 5.0, 6.0, 7.0}


def test_same_seed_same_sequence() -> None:
    def run(seed: int):
        rng = random.Random(seed)
        intro = individual_intro(rng, BULBS)
        return intro, [individual_step(rng, BULBS, None) for _ in range(20)]

    assert run(42) == run(42)
    assert run(42) != run(43)
