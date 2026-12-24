"""Constants for Ceiling Lights."""

from __future__ import annotations

DOMAIN = "ceiling_lights"
TITLE = "Ceiling Lights"

SUBENTRY_ROOM_PROFILE = "room_profile"

# The wheel integration whose public event entities a room profile consumes.
UPSTREAM_DOMAIN = "ikea_bilresa"
UPSTREAM_BINDING_SUBENTRY = "binding"
UPSTREAM_NODE_ID = "node_id"
UPSTREAM_CHANNEL = "channel"

CONF_NAME = "name"
CONF_WHEEL = "wheel"
CONF_LIGHTS = "lights"
CONF_BEHAVIOUR = "behaviour"
CONF_BRIGHTNESS_STEP = "brightness_step"
CONF_HUE_STEP = "hue_step"
CONF_SATURATION_STEP = "saturation_step"
CONF_BRIGHTNESS_FLOOR = "brightness_floor"
CONF_WHITE_KELVIN = "white_kelvin"
CONF_TRANSITION = "transition"
CONF_VERIFY_DELAY = "verify_delay"

STORAGE_VERSION = 1
# Wheel adjustments are saved after this quiet period; effect changes at once.
SAVE_DELAY = 2.0
# A wheel event older than this is a restored state, not a gesture.
EVENT_FRESHNESS = 5.0
# A deleted room waits at most this long for its bulbs to be restored.
RESTORE_DRAIN = 5.0

ISSUE_CHANNEL_CONFLICT = "channel_conflict"
ISSUE_WHEEL_MISSING = "wheel_missing"
