"""Colour effect phases with a seeded random source."""

from __future__ import annotations

import random

import pytest

from custom_components.ceiling_lights.core.effect import (
    PALETTE,
    group_phase,
    individual_cycle,
    individual_start,
    neighbour_colours,
)

BULBS = [f"light.bulb_{n}" for n in range(1, 11)]


def test_palette_is_weighted_red_and_green() -> None:
    assert sorted(PALETTE) == [(0, 100), (0, 100), (45, 100), (120, 100), (120, 100), (240, 100)]


@pytest.mark.parametrize("seed", range(200))
def test_neighbours_never_share_a_colour(seed: int) -> None:
    colours = neighbour_colours(random.Random(seed), BULBS)
    assert len(colours) == len(BULBS)
    assert all(colour in PALETTE for colour in colours)
    assert all(a != b for a, b in zip(colours, colours[1:], strict=False))


def test_neighbour_colours_still_vary() -> None:
    rng = random.Random(5)
    seen = {colour for _ in range(50) for colour in neighbour_colours(rng, BULBS)}
    assert seen == set(PALETTE)


def test_individual_starts_by_fading_to_dark() -> None:
    [phase] = individual_start(BULBS)
    [call] = phase.calls
    assert (call.service, call.bulbs, call.data) == ("turn_off", tuple(BULBS), {"transition": 1.0})
    assert phase.wait == 2.0  # the fade, then a moment of darkness


def test_individual_cycle_ramps_flickers_and_dims() -> None:
    phases = individual_cycle(random.Random(3), BULBS)
    ramp, *flicker, dim = phases

    # 1. Every bulb ramps up quickly in its own colour, neighbours differing.
    assert [call.bulbs for call in ramp.calls] == [(bulb,) for bulb in BULBS]
    colours = [tuple(call.data["hs_color"]) for call in ramp.calls]
    assert colours == neighbour_colours(random.Random(3), BULBS)
    assert {call.data["brightness_pct"] for call in ramp.calls} == {100}
    assert {call.data["transition"] for call in ramp.calls} == {1.0}
    assert ramp.wait == 1.0

    # 2. For five seconds each bulb alternates dim and bright every 2 s, on its
    #    own schedule, one command at a time and in its own colour.
    colour_of = dict(zip(BULBS, colours, strict=True))
    assert sum(phase.wait for phase in flicker) == pytest.approx(5.0)
    times, changes = 0.0, {}
    for phase in flicker:
        [call] = phase.calls
        assert call.service == "turn_on"
        assert tuple(call.data["hs_color"]) == colour_of[call.bulbs[0]]
        assert call.data["transition"] == 1.5
        changes.setdefault(call.bulbs[0], []).append((times, call.data["brightness_pct"]))
        times += phase.wait
    assert set(changes) == set(BULBS)
    for history in changes.values():
        starts = [at for at, _ in history]
        assert starts[0] < 2.0
        assert [b - a for a, b in zip(starts, starts[1:], strict=False)] == pytest.approx(
            [2.0] * (len(starts) - 1)
        )
        for n, (_, brightness) in enumerate(history):
            assert (30 <= brightness <= 50) if n % 2 == 0 else (80 <= brightness <= 100)
    # Schedules are evenly offset: 10 bulbs, one command every 0.2 s.
    assert {round(phase.wait, 6) for phase in flicker[:-1]} == {0.2}

    # 3. Finally everything dims slowly to dark and stays dark for a moment.
    [call] = dim.calls
    assert (call.service, call.bulbs, call.data) == ("turn_off", tuple(BULBS), {"transition": 5.0})
    assert dim.wait == 6.0


def test_each_cycle_picks_new_colours() -> None:
    rng = random.Random(8)
    first = [tuple(c.data["hs_color"]) for c in individual_cycle(rng, BULBS)[0].calls]
    second = [tuple(c.data["hs_color"]) for c in individual_cycle(rng, BULBS)[0].calls]
    assert first != second


def test_single_bulb_alternates_every_two_seconds() -> None:
    ramp, *flicker, _ = individual_cycle(random.Random(1), ["light.only"])
    assert len(ramp.calls) == 1
    assert [phase.wait for phase in flicker] == [2.0, 2.0, 1.0]
    levels = [phase.calls[0].data["brightness_pct"] for phase in flicker]
    assert levels[0] <= 50 and levels[1] >= 80 and levels[2] <= 50


def test_group_colours_all_bulbs_together() -> None:
    rng = random.Random(11)
    waits = set()
    for _ in range(200):
        phase = group_phase(rng, BULBS)
        [call] = phase.calls
        assert call.bulbs == tuple(BULBS)
        assert tuple(call.data["hs_color"]) in PALETTE
        assert 50 <= call.data["brightness_pct"] <= 100
        assert call.data["transition"] == 2.5
        waits.add(phase.wait)
    assert waits == {4.0, 5.0, 6.0, 7.0}


def test_same_seed_same_sequence() -> None:
    def run(seed: int):
        rng = random.Random(seed)
        return [individual_cycle(rng, BULBS) for _ in range(3)]

    assert run(42) == run(42)
    assert run(42) != run(43)
