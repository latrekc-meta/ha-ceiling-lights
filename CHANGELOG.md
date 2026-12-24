# Changelog

## [0.1.0] - 2026-12-24

### Added

- Room colour profiles: a config sub-entry that binds one IKEA BILRESA scroll
  wheel (all three channels) to a list of lights. Channel 1 sets brightness,
  channel 2 hue and channel 3 saturation; a channel 2 or 3 press resets to
  white.
- State per profile (hue, saturation, brightness, on/off, white mode, effect
  mode and pre-effect snapshot), stored across restarts.
- Latest-wins command coalescing with one verified resend to bulbs that did
  not follow.
- Ambient colour effect on channel 1 double/triple press, restoring every bulb
  when switched off and resuming after a restart. Individual mode repeats an
  on, flicker and dim cycle with a colour per bulb, never the same colour on
  neighbouring bulbs (by order in the lights list). While lit, each bulb
  alternates dim and bright every 2 s on its own evenly offset schedule.
  Group mode recolours all bulbs together.
- Effect commands are delivered per bulb without blocking the animation (at
  most one in flight and one queued per bulb), and wheel commands stop
  waiting after 3 s, so an unresponsive bulb can't freeze either.
- Effect mode select and hue, saturation and brightness number entities per
  room.
- Refusal of profiles whose wheel channels already have an IKEA BILRESA
  control binding, and a Repairs warning when one is added later.
- Deployment through ha-deploy-kit (`scripts/deploy.sh`).
- Integration icon and logo, drawn after the KAJPLATS GU10 colour bulb.
