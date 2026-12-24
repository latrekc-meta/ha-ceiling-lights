"""One room profile at runtime: gestures in, coalesced light commands out.

Home Assistant-free. The runtime hands in a light gateway, and tests hand in
a fake clock and a seeded random source, so every timing and every random
choice is reproducible.
"""

from __future__ import annotations

import asyncio
import logging
import random
from collections.abc import Callable, Coroutine, Mapping, Sequence
from contextlib import suppress
from dataclasses import replace
from typing import Any, Protocol

from .effect import EffectStep, group_step, individual_intro, individual_step
from .profile import (
    CHANNEL_BRIGHTNESS,
    DOUBLE_PRESS,
    STATE_OFF,
    STATE_ON,
    TRIPLE_PRESS,
    BulbState,
    EffectMode,
    Gesture,
    Options,
    Output,
    ProfileState,
    apply_gesture,
    desired_output,
    fallback_call,
    mismatched,
    next_effect_mode,
    output_call,
    restore_call,
    set_value,
)

_LOGGER = logging.getLogger(__name__)

TaskFactory = Callable[[Coroutine[Any, Any, None], str], asyncio.Task[None]]


class LightGateway(Protocol):
    """How a controller talks to the bulbs."""

    async def async_call(self, service: str, bulbs: Sequence[str], data: Mapping[str, Any]) -> None:
        """Call a light service; failures are logged, never raised."""

    def read(self, bulb: str) -> BulbState | None:
        """The bulb's current state, None when it does not exist."""


class Clock:
    """Real time. Tests substitute a clock they advance by hand."""

    async def sleep(self, seconds: float) -> None:
        await asyncio.sleep(seconds)

    async def wait_for(self, event: asyncio.Event, timeout: float) -> bool:
        """Wait for the event; False when the timeout passes first."""
        try:
            async with asyncio.timeout(timeout):
                await event.wait()
        except TimeoutError:
            return False
        return True


def _default_task_factory(coro: Coroutine[Any, Any, None], name: str) -> asyncio.Task[None]:
    return asyncio.get_running_loop().create_task(coro, name=name)


class RoomController:
    """State, output worker and effect loop for one room profile."""

    def __init__(
        self,
        name: str,
        lights: Sequence[str],
        options: Options,
        state: ProfileState,
        gateway: LightGateway,
        *,
        clock: Clock | None = None,
        rng: random.Random | None = None,
        create_task: TaskFactory | None = None,
        persist: Callable[[bool], None] | None = None,
    ) -> None:
        self.name = name
        self.lights = tuple(lights)
        self.options = options
        self._state = state
        self._gateway = gateway
        self._clock = clock or Clock()
        self._rng = rng or random.Random()
        self._create_task = create_task or _default_task_factory
        self._persist = persist or (lambda urgent: None)
        self._listeners: list[Callable[[], None]] = []
        self._dirty = asyncio.Event()
        self._effect_lock = asyncio.Lock()
        self._output_task: asyncio.Task[None] | None = None
        self._effect_task: asyncio.Task[None] | None = None
        self._pending: set[asyncio.Task[None]] = set()
        self._stopped = False

    @property
    def state(self) -> ProfileState:
        return self._state

    def add_listener(self, listener: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener)

    # Lifecycle -------------------------------------------------------------

    def start(self) -> None:
        """Start the output worker. The effect resumes via `resume_effect`."""
        self._output_task = self._create_task(self._output_loop(), f"{self.name} output")

    def resume_effect(self) -> None:
        """Continue a persisted effect, e.g. once Home Assistant has started."""
        if self._stopped or self._effect_task is not None:
            return
        if self._state.effect_mode != EffectMode.OFF:
            self._start_effect(self._state.effect_mode)

    async def async_stop(self) -> None:
        """Cancel every task; lights stay as they are and state stays saved."""
        self._stopped = True
        tasks = [t for t in (self._output_task, self._effect_task, *self._pending) if t]
        self._output_task = self._effect_task = None
        self._pending.clear()
        for task in tasks:
            task.cancel()
        for task in tasks:
            with suppress(asyncio.CancelledError):
                await task

    # Inputs ----------------------------------------------------------------

    def handle_gesture(self, gesture: Gesture) -> None:
        if gesture.channel == CHANNEL_BRIGHTNESS and gesture.kind in (DOUBLE_PRESS, TRIPLE_PRESS):
            presses = 2 if gesture.kind == DOUBLE_PRESS else 3
            self._spawn(self.async_effect_press(presses), f"{self.name} effect press")
            return
        if self._state.effect_mode != EffectMode.OFF:
            return
        new = apply_gesture(self._state, gesture, self.options)
        if new is None:
            return
        self._update(new)
        self._dirty.set()

    def set_value(self, key: str, value: float) -> None:
        """Number entities. While the effect runs the value is only stored."""
        self._update(set_value(self._state, key, value))
        if self._state.effect_mode == EffectMode.OFF:
            self._dirty.set()

    async def async_effect_press(self, presses: int) -> None:
        async with self._effect_lock:
            await self._set_effect_mode(next_effect_mode(self._state.effect_mode, presses))

    async def async_set_effect_mode(self, mode: EffectMode) -> None:
        async with self._effect_lock:
            await self._set_effect_mode(EffectMode(mode))

    # Internals -------------------------------------------------------------

    def _spawn(self, coro: Coroutine[Any, Any, None], name: str) -> None:
        if self._stopped:
            coro.close()
            return
        task = self._create_task(coro, name)
        self._pending.add(task)
        task.add_done_callback(self._pending.discard)

    def _update(self, state: ProfileState, *, urgent: bool = False) -> None:
        self._state = state
        self._persist(urgent)
        for listener in list(self._listeners):
            listener()

    async def _send(self, output: Output, bulbs: Sequence[str]) -> None:
        service, data = output_call(output, self.options.transition)
        await self._gateway.async_call(service, bulbs, data)

    async def _output_loop(self) -> None:
        """Latest-wins: gestures made while a command is in flight collapse into one."""
        while True:
            await self._dirty.wait()
            self._dirty.clear()
            try:
                if self._state.effect_mode != EffectMode.OFF:
                    continue
                output = desired_output(self._state, self.options)
                await self._send(output, self.lights)
                if await self._clock.wait_for(self._dirty, self.options.verify_delay):
                    continue  # a newer gesture supersedes this output
                if self._state.effect_mode == EffectMode.OFF:
                    await self._verify(output)
            except Exception:
                _LOGGER.exception("%s: applying the light output failed", self.name)

    async def _verify(self, output: Output) -> None:
        """Resend once, to the bulbs that did not take the output. Never loops."""
        readings = {bulb: self._gateway.read(bulb) for bulb in self.lights}
        bad = mismatched(output, self.lights, readings)
        if not bad:
            return
        unavailable = [
            bulb
            for bulb in bad
            if readings[bulb] is None or readings[bulb].state not in (STATE_ON, STATE_OFF)
        ]
        if unavailable:
            _LOGGER.debug("%s: %s unavailable, retrying once", self.name, ", ".join(unavailable))
        _LOGGER.debug("%s: resending to %s", self.name, ", ".join(bad))
        await self._send(output, bad)

    async def _set_effect_mode(self, mode: EffectMode) -> None:
        current = self._state.effect_mode
        if mode == current or self._stopped:
            return
        await self._cancel_effect()
        if mode == EffectMode.OFF:
            snapshot = self._state.snapshot
            self._update(replace(self._state, effect_mode=mode, snapshot=None), urgent=True)
            await self._restore(snapshot)
            return
        changes: dict[str, Any] = {"effect_mode": mode}
        if current == EffectMode.OFF:
            self._dirty.clear()
            changes["snapshot"] = {bulb: self._gateway.read(bulb) for bulb in self.lights}
        self._update(replace(self._state, **changes), urgent=True)
        self._start_effect(mode)

    async def _restore(self, snapshot: Mapping[str, BulbState | None] | None) -> None:
        white = self.options.white_kelvin
        if snapshot is None:
            service, data = fallback_call(white)
            await self._gateway.async_call(service, self.lights, data)
            return
        calls = []
        for bulb in self.lights:
            service, data = restore_call(snapshot.get(bulb), white)
            calls.append(self._gateway.async_call(service, (bulb,), data))
        await asyncio.gather(*calls, return_exceptions=True)

    def _start_effect(self, mode: EffectMode) -> None:
        self._effect_task = self._create_task(self._run_effect(mode), f"{self.name} effect")

    async def _cancel_effect(self) -> None:
        task, self._effect_task = self._effect_task, None
        if task is None:
            return
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task

    async def _send_step(self, step: EffectStep) -> None:
        await self._gateway.async_call(
            "turn_on",
            step.bulbs,
            {
                "hs_color": list(step.hs_color),
                "brightness_pct": step.brightness_pct,
                "transition": step.transition,
            },
        )

    async def _run_effect(self, mode: EffectMode) -> None:
        if not self.lights:
            return
        try:
            if mode == EffectMode.GROUP:
                while True:
                    step = group_step(self._rng, self.lights)
                    await self._send_step(step)
                    await self._clock.sleep(step.wait)
            for step in individual_intro(self._rng, self.lights):
                await self._send_step(step)
            last: str | None = None
            while True:
                step = individual_step(self._rng, self.lights, last)
                last = step.bulbs[0]
                await self._send_step(step)
                await self._clock.sleep(step.wait)
        except asyncio.CancelledError:
            raise
        except Exception:
            _LOGGER.exception("%s: the colour effect stopped", self.name)
