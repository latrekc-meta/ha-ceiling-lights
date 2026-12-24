"""Home Assistant side of the room profiles: storage, wheel events, issues."""

from __future__ import annotations

import logging
import random
from collections.abc import Callable, Coroutine, Mapping, Sequence
from typing import Any

from homeassistant.config_entries import (
    SIGNAL_CONFIG_ENTRY_CHANGED,
    ConfigEntry,
    ConfigEntryChange,
    ConfigSubentry,
)
from homeassistant.const import ATTR_ENTITY_ID, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import (
    CONF_LIGHTS,
    CONF_WHEEL,
    DOMAIN,
    EVENT_FRESHNESS,
    ISSUE_CHANNEL_CONFLICT,
    ISSUE_WHEEL_MISSING,
    RESTORE_DRAIN,
    SAVE_DELAY,
    STORAGE_VERSION,
    SUBENTRY_ROOM_PROFILE,
    UPSTREAM_DOMAIN,
)
from .core.controller import Clock, RoomController
from .core.profile import (
    GESTURE_KINDS,
    BulbState,
    EffectMode,
    Gesture,
    Options,
    ProfileState,
    state_from_dict,
    state_to_dict,
)
from .wheel import Wheel, binding_conflicts, format_channels, resolve_wheel

_LOGGER = logging.getLogger(__name__)


def make_clock() -> Clock:
    """Overridden in tests with a clock they advance by hand."""
    return Clock()


def make_rng() -> random.Random:
    """One independent random source per room; overridden in tests with a seed."""
    return random.Random()


def storage_key(subentry_id: str) -> str:
    return f"{DOMAIN}.{subentry_id}"


def resolve_ref(hass: HomeAssistant, ref: str) -> str | None:
    """Current entity ID for a stored entity registry ID or entity ID."""
    return er.async_resolve_entity_id(er.async_get(hass), ref)


def to_ref(hass: HomeAssistant, entity_id: str) -> str:
    """Registry ID for an entity, so renaming it keeps the profile working."""
    entry = er.async_get(hass).async_get(entity_id)
    return entry.id if entry else entity_id


def gesture_from_attributes(channel: int, attributes: Mapping[str, Any]) -> Gesture | None:
    kind = attributes.get("event_type")
    if kind not in GESTURE_KINDS:
        return None
    try:
        notches = int(attributes.get("notches") or 1)
    except (TypeError, ValueError):
        notches = 1
    return Gesture(channel=channel, kind=kind, notches=notches)


class HaLightGateway:
    """Light services and states through Home Assistant."""

    def __init__(self, hass: HomeAssistant, name: str) -> None:
        self._hass = hass
        self._name = name

    async def async_call(self, service: str, bulbs: Sequence[str], data: Mapping[str, Any]) -> None:
        try:
            await self._hass.services.async_call(
                "light",
                service,
                {**data, ATTR_ENTITY_ID: list(bulbs)},
                blocking=True,
            )
        except Exception as err:  # one bad bulb must not stop the room
            _LOGGER.warning(
                "%s: light.%s for %s failed: %s", self._name, service, ", ".join(bulbs), err
            )

    def read(self, bulb: str) -> BulbState | None:
        state = self._hass.states.get(bulb)
        if state is None:
            return None
        hs = state.attributes.get("hs_color")
        return BulbState(
            state=state.state,
            brightness=state.attributes.get("brightness"),
            hs_color=(float(hs[0]), float(hs[1])) if hs else None,
            color_temp_kelvin=state.attributes.get("color_temp_kelvin"),
            color_mode=state.attributes.get("color_mode"),
        )


class RoomRuntime:
    """One room profile sub-entry: its controller, store, wheel and issues."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, subentry: ConfigSubentry) -> None:
        self.hass = hass
        self.entry = entry
        self.subentry_id = subentry.subentry_id
        self.title = subentry.title
        self.device_id: str = subentry.data[CONF_WHEEL]
        self.lights = self._resolve_lights(subentry.data.get(CONF_LIGHTS, []))
        self.options = Options.from_mapping(subentry.data)
        self.store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, storage_key(self.subentry_id)
        )
        self.controller: RoomController
        self.wheel = Wheel(node_id=None, channels={})
        self._channel_of: dict[str, int] = {}
        self._last_stamp: dict[str, str] = {}
        self._unsubs: list[Callable[[], None]] = []
        self._shut_down = False

    def _resolve_lights(self, refs: Sequence[str]) -> list[str]:
        lights = []
        for ref in refs:
            entity_id = resolve_ref(self.hass, ref)
            if entity_id is None:
                _LOGGER.warning("%s: a configured light no longer exists", self.title)
                continue
            lights.append(entity_id)
        return lights

    async def async_setup(self) -> None:
        stored = await self.store.async_load()
        state = state_from_dict(stored) if stored is not None else ProfileState()
        self.controller = RoomController(
            self.title,
            self.lights,
            self.options,
            state,
            HaLightGateway(self.hass, self.title),
            clock=make_clock(),
            rng=make_rng(),
            create_task=self._create_task,
            persist=self._persist,
        )

    def _create_task(self, coro: Coroutine[Any, Any, None], name: str):
        return self.entry.async_create_background_task(self.hass, coro, name)

    def _data(self) -> dict[str, Any]:
        return state_to_dict(self.controller.state)

    def _persist(self, urgent: bool) -> None:
        # A zero delay still writes on the next loop pass, and unlike a direct
        # save it is cancelled cleanly when the room is deleted.
        self.store.async_delay_save(self._data, 0 if urgent else SAVE_DELAY)

    @callback
    def async_start(self) -> None:
        self.controller.start()
        self.wheel = resolve_wheel(self.hass, self.device_id)
        self._channel_of = {entity_id: ch for ch, entity_id in self.wheel.channels.items()}
        for entity_id in self._channel_of:
            if (state := self.hass.states.get(entity_id)) is not None:
                self._last_stamp[entity_id] = state.state
        self._sync_wheel_issue()
        if self._channel_of:
            self._unsubs.append(
                async_track_state_change_event(
                    self.hass, list(self._channel_of), self._handle_wheel_event
                )
            )
        self._sync_conflict_issue()
        self._unsubs.append(
            async_dispatcher_connect(
                self.hass, SIGNAL_CONFIG_ENTRY_CHANGED, self._handle_entry_changed
            )
        )
        self._unsubs.append(async_at_started(self.hass, self._handle_started))

    @callback
    def _handle_started(self, hass: HomeAssistant) -> None:
        self.controller.resume_effect()

    @callback
    def _handle_wheel_event(self, event: Event[EventStateChangedData]) -> None:
        entity_id = event.data["entity_id"]
        new_state = event.data["new_state"]
        if new_state is None or new_state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return
        # Coming back from unavailable restores the last event's timestamp.
        if self._last_stamp.get(entity_id) == new_state.state:
            return
        self._last_stamp[entity_id] = new_state.state
        fired = dt_util.parse_datetime(new_state.state)
        if fired is None:
            return
        if abs((dt_util.utcnow() - fired).total_seconds()) > EVENT_FRESHNESS:
            return
        gesture = gesture_from_attributes(self._channel_of[entity_id], new_state.attributes)
        if gesture is not None:
            self.controller.handle_gesture(gesture)

    @callback
    def _handle_entry_changed(self, change: ConfigEntryChange, entry: ConfigEntry) -> None:
        if entry.domain == UPSTREAM_DOMAIN:
            self._sync_conflict_issue()

    def _sync_conflict_issue(self) -> None:
        issue_id = f"{ISSUE_CHANNEL_CONFLICT}_{self.subentry_id}"
        conflicts = binding_conflicts(self.hass, self.wheel)
        if not conflicts:
            ir.async_delete_issue(self.hass, DOMAIN, issue_id)
            return
        _LOGGER.warning(
            "%s: wheel channel(s) %s also have a %s binding; both will react",
            self.title,
            format_channels(conflicts),
            UPSTREAM_DOMAIN,
        )
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            issue_id,
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=ISSUE_CHANNEL_CONFLICT,
            translation_placeholders={
                "room": self.title,
                "channels": format_channels(conflicts),
            },
        )

    def _sync_wheel_issue(self) -> None:
        issue_id = f"{ISSUE_WHEEL_MISSING}_{self.subentry_id}"
        if self.wheel.complete:
            ir.async_delete_issue(self.hass, DOMAIN, issue_id)
            return
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            issue_id,
            is_fixable=False,
            severity=ir.IssueSeverity.ERROR,
            translation_key=ISSUE_WHEEL_MISSING,
            translation_placeholders={
                "room": self.title,
                "channels": format_channels(self.wheel.missing),
            },
        )

    async def async_shutdown(self) -> None:
        """Stop listening and tasks, and save now so a quick reload loses nothing."""
        if self._shut_down:
            return
        self._shut_down = True
        while self._unsubs:
            self._unsubs.pop()()
        await self.controller.async_stop()
        await self.store.async_save(self._data())

    async def async_removed(self) -> None:
        """The sub-entry was deleted: hand the bulbs back and forget the room."""
        await self.controller.async_set_effect_mode(EffectMode.OFF)
        await self.controller.async_drain(RESTORE_DRAIN)
        await self.async_shutdown()
        await self.store.async_remove()
        for issue in (ISSUE_CHANNEL_CONFLICT, ISSUE_WHEEL_MISSING):
            ir.async_delete_issue(self.hass, DOMAIN, f"{issue}_{self.subentry_id}")


class CeilingLightsRuntime:
    """All room profiles of the config entry, each fully independent."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.rooms: dict[str, RoomRuntime] = {}

    async def async_setup(self) -> None:
        for subentry in self.entry.subentries.values():
            if subentry.subentry_type != SUBENTRY_ROOM_PROFILE:
                continue
            room = RoomRuntime(self.hass, self.entry, subentry)
            await room.async_setup()
            self.rooms[subentry.subentry_id] = room

    @callback
    def async_start(self) -> None:
        for room in self.rooms.values():
            room.async_start()

    async def async_release_removed(self) -> None:
        for subentry_id, room in list(self.rooms.items()):
            if subentry_id not in self.entry.subentries:
                await room.async_removed()
                del self.rooms[subentry_id]

    async def async_shutdown(self) -> None:
        for room in self.rooms.values():
            await room.async_shutdown()
