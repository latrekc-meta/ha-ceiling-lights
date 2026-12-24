"""The Ceiling Lights entry and its room colour profile sub-entries."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentry,
    ConfigSubentryFlow,
    SubentryFlowResult,
)
from homeassistant.const import DEGREE, PERCENTAGE, UnitOfTime
from homeassistant.core import callback
from homeassistant.data_entry_flow import section
from homeassistant.helpers import selector

from .const import (
    CONF_BEHAVIOUR,
    CONF_BRIGHTNESS_FLOOR,
    CONF_BRIGHTNESS_STEP,
    CONF_HUE_STEP,
    CONF_LIGHTS,
    CONF_NAME,
    CONF_SATURATION_STEP,
    CONF_TRANSITION,
    CONF_VERIFY_DELAY,
    CONF_WHEEL,
    CONF_WHITE_KELVIN,
    DOMAIN,
    SUBENTRY_ROOM_PROFILE,
    TITLE,
    UPSTREAM_DOMAIN,
)
from .core.profile import Options
from .runtime import resolve_ref, to_ref
from .wheel import binding_conflicts, format_channels, resolve_wheel

try:  # Home Assistant 2026 replaced voluptuous with the API-compatible probatio.
    import probatio as vol
except ImportError:  # pragma: no cover - older Home Assistant
    import voluptuous as vol


def _number(low: float, high: float, step: float, unit: str) -> selector.NumberSelector:
    return selector.NumberSelector(
        selector.NumberSelectorConfig(
            min=low,
            max=high,
            step=step,
            unit_of_measurement=unit,
            mode=selector.NumberSelectorMode.BOX,
        )
    )


# The brightness floor starts at 1 so scrolling down can never switch off.
BEHAVIOUR_FIELDS: dict[str, selector.NumberSelector] = {
    CONF_BRIGHTNESS_STEP: _number(1, 50, 1, PERCENTAGE),
    CONF_HUE_STEP: _number(1, 90, 1, DEGREE),
    CONF_SATURATION_STEP: _number(1, 50, 1, PERCENTAGE),
    CONF_BRIGHTNESS_FLOOR: _number(1, 50, 1, PERCENTAGE),
    CONF_WHITE_KELVIN: _number(2000, 6500, 50, "K"),
    CONF_TRANSITION: _number(0, 5, 0.1, UnitOfTime.SECONDS),
    CONF_VERIFY_DELAY: _number(0.1, 5, 0.1, UnitOfTime.SECONDS),
}


def _schema() -> vol.Schema:
    defaults = asdict(Options())
    return vol.Schema(
        {
            vol.Required(CONF_NAME): selector.TextSelector(),
            vol.Required(CONF_WHEEL): selector.DeviceSelector(
                selector.DeviceSelectorConfig(
                    entity=[
                        selector.EntityFilterSelectorConfig(
                            integration=UPSTREAM_DOMAIN, domain="event"
                        )
                    ]
                )
            ),
            vol.Required(CONF_LIGHTS): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="light", multiple=True)
            ),
            vol.Required(CONF_BEHAVIOUR): section(
                vol.Schema(
                    {
                        vol.Required(key, default=defaults[key]): field
                        for key, field in BEHAVIOUR_FIELDS.items()
                    }
                ),
                {"collapsed": True},
            ),
        }
    )


class CeilingLightsConfigFlow(ConfigFlow, domain=DOMAIN):
    """One entry; each room is a room colour profile sub-entry."""

    VERSION = 1

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        return {SUBENTRY_ROOM_PROFILE: RoomProfileSubentryFlow}

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(title=TITLE, data={})
        return self.async_show_form(step_id="user")


class RoomProfileSubentryFlow(ConfigSubentryFlow):
    """Bind one wheel (all three channels) to a list of lights."""

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        return self._form("user", user_input, None)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        return self._form("reconfigure", user_input, self._get_reconfigure_subentry())

    def _form(
        self, step_id: str, user_input: dict[str, Any] | None, current: ConfigSubentry | None
    ) -> SubentryFlowResult:
        errors: dict[str, str] = {}
        placeholders: dict[str, str] = {"channels": ""}
        if user_input is not None:
            data, errors, placeholders = self._validate(user_input, current)
            if not errors:
                title = user_input[CONF_NAME].strip()
                if current is None:
                    return self.async_create_entry(
                        title=title, data=data, unique_id=data[CONF_WHEEL]
                    )
                return self.async_update_and_abort(
                    self._get_entry(), current, title=title, data=data, unique_id=data[CONF_WHEEL]
                )
        suggested = user_input or (self._form_values(current) if current else None)
        return self.async_show_form(
            step_id=step_id,
            data_schema=self.add_suggested_values_to_schema(_schema(), suggested),
            errors=errors,
            description_placeholders=placeholders,
        )

    def _form_values(self, subentry: ConfigSubentry) -> dict[str, Any]:
        data = subentry.data
        lights = [resolve_ref(self.hass, ref) for ref in data.get(CONF_LIGHTS, [])]
        return {
            CONF_NAME: subentry.title,
            CONF_WHEEL: data.get(CONF_WHEEL),
            CONF_LIGHTS: [light for light in lights if light],
            CONF_BEHAVIOUR: asdict(Options.from_mapping(data)),
        }

    def _validate(
        self, user_input: dict[str, Any], current: ConfigSubentry | None
    ) -> tuple[dict[str, Any], dict[str, str], dict[str, str]]:
        errors: dict[str, str] = {}
        placeholders = {"channels": ""}
        if not user_input.get(CONF_NAME, "").strip():
            errors[CONF_NAME] = "name_required"
        lights = list(dict.fromkeys(user_input.get(CONF_LIGHTS) or []))
        if not lights:
            errors[CONF_LIGHTS] = "lights_required"

        device_id = user_input[CONF_WHEEL]
        wheel = resolve_wheel(self.hass, device_id)
        if not wheel.complete:
            errors[CONF_WHEEL] = "wheel_channels_missing"
            placeholders["channels"] = format_channels(wheel.missing)
        elif conflicts := binding_conflicts(self.hass, wheel):
            errors[CONF_WHEEL] = "channel_conflict"
            placeholders["channels"] = format_channels(conflicts)
        elif self._wheel_in_use(device_id, current):
            errors[CONF_WHEEL] = "wheel_in_use"

        options = Options.from_mapping(user_input.get(CONF_BEHAVIOUR, {}))
        data = {
            CONF_WHEEL: device_id,
            CONF_LIGHTS: [to_ref(self.hass, light) for light in lights],
            **asdict(options),
        }
        return data, errors, placeholders

    def _wheel_in_use(self, device_id: str, current: ConfigSubentry | None) -> bool:
        for subentry in self._get_entry().subentries.values():
            if current is not None and subentry.subentry_id == current.subentry_id:
                continue
            if (
                subentry.subentry_type == SUBENTRY_ROOM_PROFILE
                and subentry.data.get(CONF_WHEEL) == device_id
            ):
                return True
        return False
