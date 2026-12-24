"""A hand-advanced clock and simulated bulbs for controller tests."""

from __future__ import annotations

import asyncio
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from custom_components.ceiling_lights.core.profile import BulbState


async def settle(rounds: int = 50) -> None:
    """Let every ready task run until the loop is idle."""
    for _ in range(rounds):
        await asyncio.sleep(0)


class FakeClock:
    """Virtual time: sleeps only finish when the test advances the clock."""

    def __init__(self) -> None:
        self.time = 0.0
        self.sleeps: list[float] = []
        self._timers: list[tuple[float, asyncio.Future[None]]] = []

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        future: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        timer = (self.time + seconds, future)
        self._timers.append(timer)
        try:
            await future
        finally:
            if timer in self._timers:
                self._timers.remove(timer)

    async def wait_for(self, event: asyncio.Event, timeout: float) -> bool:
        if event.is_set():
            return True
        waiter = asyncio.ensure_future(event.wait())
        sleeper = asyncio.ensure_future(self.sleep(timeout))
        try:
            done, _ = await asyncio.wait({waiter, sleeper}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in (waiter, sleeper):
                task.cancel()
            await asyncio.gather(waiter, sleeper, return_exceptions=True)
        return waiter in done

    async def run(self, coro, timeout: float) -> bool:
        task = asyncio.ensure_future(coro)
        sleeper = asyncio.ensure_future(self.sleep(timeout))
        try:
            await asyncio.wait({task, sleeper}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            sleeper.cancel()
            if not task.done():
                task.cancel()
            await asyncio.gather(task, sleeper, return_exceptions=True)
        return not task.cancelled()

    async def advance(self, seconds: float) -> None:
        target = self.time + seconds
        await settle()
        while True:
            due = [t for t in self._timers if t[0] <= target and not t[1].done()]
            if not due:
                break
            deadline, future = min(due, key=lambda t: t[0])
            self.time = max(self.time, deadline)
            future.set_result(None)
            await settle()
        self.time = target
        await settle()


@dataclass(frozen=True)
class Call:
    service: str
    bulbs: tuple[str, ...]
    data: dict[str, Any]


def applied(state: BulbState | None, service: str, data: Mapping[str, Any]) -> BulbState:
    """What a bulb reports after following a light service call."""
    if service == "turn_off":
        return BulbState("off")
    previous = state if state is not None and state.state == "on" else BulbState("on")
    brightness = previous.brightness
    if "brightness_pct" in data:
        brightness = round(data["brightness_pct"] * 2.55)
    elif "brightness" in data:
        brightness = data["brightness"]
    if "color_temp_kelvin" in data:
        return BulbState("on", brightness, None, data["color_temp_kelvin"], "color_temp")
    if "hs_color" in data:
        hs = tuple(data["hs_color"])
        return BulbState("on", brightness, hs, None, "hs")
    return BulbState(
        "on", brightness, previous.hs_color, previous.color_temp_kelvin, previous.color_mode
    )


class FakeGateway:
    """Bulbs that follow commands, except those told to ignore them."""

    def __init__(self, bulbs: Iterable[str]) -> None:
        self.states: dict[str, BulbState | None] = {bulb: BulbState("off") for bulb in bulbs}
        self.calls: list[Call] = []
        self.ignore: set[str] = set()
        self.gate: asyncio.Event | None = None
        # Bulbs whose commands hang, like an unresponsive Matter peer, until released.
        self.hang: set[str] = set()
        self.release = asyncio.Event()

    async def async_call(self, service: str, bulbs: Sequence[str], data: Mapping[str, Any]) -> None:
        self.calls.append(Call(service, tuple(bulbs), dict(data)))
        if self.gate is not None:
            await self.gate.wait()
        if self.hang & set(bulbs):
            await self.release.wait()
        for bulb in bulbs:
            current = self.states.get(bulb)
            if bulb in self.ignore or (current is not None and current.state == "unavailable"):
                continue
            self.states[bulb] = applied(current, service, data)

    def read(self, bulb: str) -> BulbState | None:
        return self.states.get(bulb)
