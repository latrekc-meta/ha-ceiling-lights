"""Room controller: coalescing, verify/retry, colour effect and isolation."""

from __future__ import annotations

import asyncio
import logging
import random
from dataclasses import replace

import pytest

from custom_components.ceiling_lights.core.controller import RoomController
from custom_components.ceiling_lights.core.effect import PALETTE
from custom_components.ceiling_lights.core.profile import (
    BulbState,
    EffectMode,
    Gesture,
    Options,
    ProfileState,
)
from tests.fakes import Call, FakeClock, FakeGateway, settle

BULBS = ("light.a", "light.b", "light.c")
UP = Gesture(1, "rotate_up")
DOWN = Gesture(1, "rotate_down")
DOUBLE = Gesture(1, "double_press")
TRIPLE = Gesture(1, "triple_press")


class Room:
    """A started controller with its simulated bulbs and clock."""

    def __init__(self, bulbs=BULBS, state: ProfileState | None = None, seed: int = 1) -> None:
        self.gateway = FakeGateway(bulbs)
        self.clock = FakeClock()
        self.persisted: list[bool] = []
        self.controller = RoomController(
            "Room",
            bulbs,
            Options(),
            state or ProfileState(),
            self.gateway,
            clock=self.clock,
            rng=random.Random(seed),
            persist=self.persisted.append,
        )
        self.controller.start()

    @property
    def calls(self) -> list[Call]:
        return self.gateway.calls

    async def gesture(self, *gestures: Gesture) -> None:
        for gesture in gestures:
            self.controller.handle_gesture(gesture)
        await settle()


@pytest.fixture
async def rooms():
    created: list[Room] = []

    def make(**kwargs) -> Room:
        room = Room(**kwargs)
        created.append(room)
        return room

    yield make
    for room in created:
        await room.controller.async_stop()


def each(service: str, data: dict) -> list[Call]:
    """Effect commands are delivered per bulb."""
    return [Call(service, (bulb,), data) for bulb in BULBS]


def white(brightness: float) -> dict:
    return {"brightness_pct": brightness, "transition": 0.1, "color_temp_kelvin": 3600}


# Wheel output ------------------------------------------------------------------


async def test_gesture_updates_state_and_sends_one_call_to_all_bulbs(rooms) -> None:
    room = rooms(state=ProfileState(brightness=50))
    await room.gesture(UP)
    assert room.controller.state.brightness == 55
    assert room.calls == [Call("turn_on", BULBS, white(55))]
    await room.clock.advance(0.4)
    assert len(room.calls) == 1  # every bulb followed, nothing to resend


async def test_press_off_sends_turn_off(rooms) -> None:
    room = rooms()
    await room.gesture(Gesture(1, "press"))
    assert room.calls == [Call("turn_off", BULBS, {"transition": 0.1})]


async def test_rapid_gestures_send_only_the_latest_state(rooms) -> None:
    room = rooms(state=ProfileState(brightness=50))
    room.gateway.gate = gate = asyncio.Event()
    await room.gesture(UP)
    assert room.calls == [Call("turn_on", BULBS, white(55))]
    await room.gesture(UP, UP, UP, UP)
    assert room.controller.state.brightness == 75  # state follows every gesture
    assert len(room.calls) == 1  # while the first command is in flight
    gate.set()
    await settle()
    assert room.calls == [
        Call("turn_on", BULBS, white(55)),
        Call("turn_on", BULBS, white(75)),
    ]
    await room.clock.advance(0.4)
    assert len(room.calls) == 2


async def test_gesture_during_verify_wait_supersedes_the_old_output(rooms) -> None:
    room = rooms(state=ProfileState(brightness=50))
    room.gateway.ignore = {"light.b"}
    await room.gesture(UP)
    await room.clock.advance(0.3)
    await room.gesture(UP)
    assert [call.data["brightness_pct"] for call in room.calls] == [55, 60]
    await room.clock.advance(0.3)
    assert len(room.calls) == 2  # the delay restarted with the newest gesture
    await room.clock.advance(0.1)
    assert room.calls[-1] == Call("turn_on", ("light.b",), white(60))


async def test_verify_resends_once_to_mismatched_bulbs_only(rooms) -> None:
    room = rooms(state=ProfileState(brightness=50))
    room.gateway.ignore = {"light.b"}
    await room.gesture(DOWN)
    await room.clock.advance(0.39)
    assert len(room.calls) == 1
    await room.clock.advance(0.01)
    assert room.calls == [
        Call("turn_on", BULBS, white(45)),
        Call("turn_on", ("light.b",), white(45)),
    ]
    await room.clock.advance(30)
    assert len(room.calls) == 2  # never a retry loop


async def test_verify_detects_wrong_colour_not_just_state(rooms) -> None:
    state = ProfileState(white_mode=False, hue=100, saturation=50)
    room = rooms(state=state)
    await room.gesture(Gesture(2, "rotate_up"))
    room.gateway.states["light.c"] = BulbState("on", 255, (100, 50), None, "hs")
    await room.clock.advance(0.4)
    assert room.calls[-1].bulbs == ("light.c",)
    assert room.calls[-1].data["hs_color"] == [110, 50]


async def test_unavailable_bulb_gets_one_retry_and_a_debug_log(rooms, caplog) -> None:
    caplog.set_level(logging.DEBUG, "custom_components.ceiling_lights")
    room = rooms()
    room.gateway.states["light.c"] = BulbState("unavailable")
    await room.gesture(Gesture(1, "press"))
    await room.clock.advance(0.4)
    assert room.calls[-1] == Call("turn_off", ("light.c",), {"transition": 0.1})
    assert "light.c unavailable, retrying once" in caplog.text
    await room.clock.advance(60)
    assert len(room.calls) == 2


async def test_hanging_bulb_does_not_stall_the_wheel(rooms, caplog) -> None:
    caplog.set_level(logging.DEBUG, "custom_components.ceiling_lights")
    room = rooms(state=ProfileState(brightness=50))
    room.gateway.hang = {"light.b"}
    await room.gesture(UP)
    await room.gesture(UP)
    assert len(room.calls) == 1  # the first command is still waiting on light.b
    await room.clock.advance(3.0)
    assert room.calls[-1] == Call("turn_on", BULBS, white(60))
    assert "still unconfirmed after 3.0 s" in caplog.text


async def test_ignored_gestures_send_nothing(rooms) -> None:
    room = rooms()
    await room.gesture(Gesture(1, "hold"), Gesture(2, "double_press"))
    assert room.calls == []
    assert room.persisted == []


async def test_wheel_changes_persist_lazily(rooms) -> None:
    room = rooms()
    await room.gesture(UP)
    assert room.persisted == [False]


# Colour effect -----------------------------------------------------------------


async def test_double_press_starts_individual_effect_with_snapshot(rooms) -> None:
    room = rooms(seed=5)
    room.gateway.states["light.a"] = BulbState("on", 128, (30, 40), None, "hs")
    await room.gesture(DOUBLE)
    state = room.controller.state
    assert state.effect_mode == EffectMode.INDIVIDUAL
    assert state.snapshot == {
        "light.a": BulbState("on", 128, (30, 40), None, "hs"),
        "light.b": BulbState("off"),
        "light.c": BulbState("off"),
    }
    assert room.persisted == [True]
    # 1. All bulbs off: whatever is lit fades to dark first.
    assert room.calls == each("turn_off", {"transition": 1.0})
    assert room.clock.sleeps == [2.0]
    # 2-3. Then every bulb ramps up quickly in its own colour.
    await room.clock.advance(2.0)
    ramp = room.calls[3:]
    assert [call.bulbs for call in ramp] == [(bulb,) for bulb in BULBS]
    assert {call.data["brightness_pct"] for call in ramp} == {100}
    assert {call.data["transition"] for call in ramp} == {1.0}
    assert all(tuple(call.data["hs_color"]) in PALETTE for call in ramp)


async def test_individual_cycle_repeats_with_neighbours_never_matching(rooms) -> None:
    room = rooms(seed=9)
    await room.gesture(DOUBLE)
    for _ in range(60):
        await room.clock.advance(0.5)
    calls = room.calls[3:]
    dims = [
        i
        for i, call in enumerate(calls)
        if call.service == "turn_off" and (i == 0 or calls[i - 1].service != "turn_off")
    ]
    assert len(dims) >= 2  # at least two full cycles in 30 s

    start = 0
    for dim in dims:
        cycle = calls[start:dim]
        ramp, flicker = cycle[:3], cycle[3:]
        colours = {call.bulbs[0]: call.data["hs_color"] for call in ramp}
        assert [call.bulbs[0] for call in ramp] == list(BULBS)
        assert colours["light.a"] != colours["light.b"]
        assert colours["light.b"] != colours["light.c"]
        # 4. Staggered dim/bright changes: one bulb per call, in its colour.
        assert len(flicker) == 8  # offsets 0, 2/3 and 4/3 s: 3 + 3 + 2 changes in 5 s
        for call in flicker:
            assert call.data["hs_color"] == colours[call.bulbs[0]]
            assert call.data["transition"] == 1.5
        # 5. Then everything dims slowly to dark.
        assert calls[dim : dim + 3] == each("turn_off", {"transition": 5.0})
        start = dim + 3
    assert 6.0 in room.clock.sleeps  # five seconds of dimming, one of darkness
    flicker_waits = {round(w, 6) for w in room.clock.sleeps if w < 1.0}
    assert flicker_waits <= {round(2 / 3, 6), round(1 / 3, 6)}  # evenly offset schedules


async def test_triple_press_switches_to_group(rooms) -> None:
    room = rooms(seed=2)
    await room.gesture(DOUBLE)
    await room.gesture(TRIPLE)
    assert room.controller.state.effect_mode == EffectMode.GROUP
    group = room.calls[-3:]
    assert [call.bulbs for call in group] == [(bulb,) for bulb in BULBS]
    data = group[0].data
    assert all(call.data == data for call in group)  # all bulbs together
    assert data["transition"] == 2.5
    assert 50 <= data["brightness_pct"] <= 100
    before = len(room.calls)
    await room.clock.advance(room.clock.sleeps[-1])
    assert len(room.calls) == before + 3
    assert all(wait in (4, 5, 6, 7) for wait in room.clock.sleeps[-2:])


async def test_hanging_bulb_does_not_stall_the_effect_or_pile_up(rooms) -> None:
    room = rooms(seed=4)
    room.gateway.hang = {"light.b"}
    await room.gesture(DOUBLE)
    for _ in range(60):
        await room.clock.advance(0.5)

    def sent_to(bulb: str) -> int:
        return sum(1 for call in room.calls if call.bulbs == (bulb,))

    # About five commands per bulb per 13 s cycle: the rhythm went on for the others.
    assert sent_to("light.a") >= 10
    assert sent_to("light.c") >= 10
    assert sent_to("light.b") == 1  # one stuck command, nothing stacked behind it

    room.gateway.hang = set()
    room.gateway.release.set()
    await settle()
    assert sent_to("light.b") == 2  # only the latest waiting command follows


async def test_triple_press_from_off_starts_individual(rooms) -> None:
    room = rooms()
    await room.gesture(TRIPLE)
    assert room.controller.state.effect_mode == EffectMode.INDIVIDUAL


async def test_gestures_are_ignored_while_the_effect_runs(rooms) -> None:
    room = rooms(state=ProfileState(brightness=50))
    await room.gesture(DOUBLE)
    before = room.controller.state
    calls = len(room.calls)
    await room.gesture(UP, Gesture(1, "press"), Gesture(2, "rotate_up"), Gesture(3, "press"))
    assert room.controller.state == before
    assert len(room.calls) == calls


async def test_wheel_output_pending_verify_does_not_clobber_the_effect(rooms) -> None:
    room = rooms()
    room.gateway.ignore = {"light.a"}
    await room.gesture(UP, DOUBLE)
    effect_calls = len(room.calls)
    await room.clock.advance(0.4)
    assert all(call.data.get("color_temp_kelvin") is None for call in room.calls[effect_calls:])


async def test_switching_off_restores_each_bulb(rooms) -> None:
    room = rooms()
    room.gateway.states.update(
        {
            "light.a": BulbState("on", 200, (30, 50), 2700, "color_temp"),
            "light.b": BulbState("on", 100, (240, 80), None, "hs"),
            "light.c": BulbState("off"),
        }
    )
    await room.gesture(DOUBLE)
    await room.clock.advance(5)
    count = len(room.calls)
    await room.gesture(DOUBLE)
    assert room.controller.state.effect_mode == EffectMode.OFF
    assert room.controller.state.snapshot is None
    assert sorted(room.calls[count:], key=lambda c: c.bulbs) == [
        Call(
            "turn_on",
            ("light.a",),
            {"transition": 1.0, "brightness": 200, "color_temp_kelvin": 2700},
        ),
        Call(
            "turn_on", ("light.b",), {"transition": 1.0, "brightness": 100, "hs_color": [240, 80]}
        ),
        Call("turn_off", ("light.c",), {"transition": 1.0}),
    ]
    await room.clock.advance(30)
    assert len(room.calls) == count + 3  # the loop is gone


async def test_switching_off_without_snapshot_falls_back_to_white(rooms) -> None:
    state = ProfileState(effect_mode=EffectMode.GROUP, snapshot=None)
    room = rooms(state=state)
    await room.controller.async_set_effect_mode(EffectMode.OFF)
    await settle()
    assert room.calls == each(
        "turn_on", {"color_temp_kelvin": 3600, "brightness_pct": 100, "transition": 1.0}
    )


async def test_bulb_unavailable_at_snapshot_comes_back_white(rooms) -> None:
    room = rooms()
    room.gateway.states["light.b"] = BulbState("unavailable")
    await room.gesture(DOUBLE)
    room.gateway.states["light.b"] = BulbState("off")
    count = len(room.calls)
    await room.controller.async_set_effect_mode(EffectMode.OFF)
    await settle()
    restored = {call.bulbs[0]: call for call in room.calls[count:]}
    assert restored["light.b"].data["color_temp_kelvin"] == 3600
    assert restored["light.a"].service == "turn_off"


async def test_switching_style_keeps_the_original_snapshot(rooms) -> None:
    room = rooms()
    room.gateway.states["light.a"] = BulbState("on", 50, None, 3000, "color_temp")
    await room.gesture(DOUBLE)
    snapshot = room.controller.state.snapshot
    await room.gesture(TRIPLE)
    await room.gesture(TRIPLE)
    assert room.controller.state.effect_mode == EffectMode.INDIVIDUAL
    assert room.controller.state.snapshot == snapshot


async def test_selecting_the_current_mode_does_nothing(rooms) -> None:
    room = rooms()
    await room.controller.async_set_effect_mode(EffectMode.OFF)
    assert room.calls == [] and room.persisted == []


async def test_resume_continues_a_persisted_effect_without_new_snapshot(rooms) -> None:
    snapshot = {"light.a": BulbState("off")}
    room = rooms(state=ProfileState(effect_mode=EffectMode.INDIVIDUAL, snapshot=snapshot))
    await settle()
    assert room.calls == []  # waits until Home Assistant has started
    room.controller.resume_effect()
    await settle()
    assert room.calls == each("turn_off", {"transition": 1.0})
    assert room.controller.state.snapshot == snapshot
    room.controller.resume_effect()  # idempotent
    await settle()
    assert len(room.calls) == 3


async def test_stop_cancels_the_effect_loop(rooms) -> None:
    room = rooms()
    await room.gesture(DOUBLE)
    await room.controller.async_stop()
    count = len(room.calls)
    await room.clock.advance(60)
    assert len(room.calls) == count
    room.controller.handle_gesture(TRIPLE)
    room.controller.resume_effect()
    await settle()
    assert len(room.calls) == count


async def test_same_seed_replays_the_same_effect(rooms) -> None:
    async def run() -> list[Call]:
        room = rooms(seed=1234)
        await room.gesture(DOUBLE)
        for _ in range(10):
            await room.clock.advance(1.8)
        return room.calls

    assert await run() == await run()


async def test_numbers_apply_now_or_wait_for_the_effect(rooms) -> None:
    room = rooms()
    room.controller.set_value("hue", 90)
    await settle()
    assert room.calls[-1].data["hs_color"] == [90, 42]
    await room.gesture(DOUBLE)
    count = len(room.calls)
    room.controller.set_value("brightness", 30)
    await settle()
    assert room.controller.state.brightness == 30
    assert len(room.calls) == count


# Isolation ----------------------------------------------------------------------


async def test_two_rooms_are_fully_isolated(rooms) -> None:
    living = rooms(bulbs=("light.l1", "light.l2"), state=ProfileState(brightness=50))
    bedroom = rooms(bulbs=("light.b1",), state=replace(ProfileState(), hue=200))
    await living.gesture(UP, DOUBLE)
    await living.clock.advance(10)
    assert bedroom.calls == []
    assert bedroom.controller.state == replace(ProfileState(), hue=200)
    assert bedroom.controller.state.effect_mode == EffectMode.OFF

    await bedroom.gesture(Gesture(2, "rotate_up"))
    assert bedroom.controller.state.hue == 210
    assert living.controller.state.hue == 27
    assert all(set(call.bulbs) <= {"light.l1", "light.l2"} for call in living.calls)

    await living.controller.async_stop()
    await bedroom.gesture(DOUBLE)
    assert bedroom.controller.state.effect_mode == EffectMode.INDIVIDUAL
