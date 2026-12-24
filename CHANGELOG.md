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
- Ambient colour effect (individual and group) on channel 1 double/triple
  press, restoring every bulb when switched off and resuming after a restart.
- Effect mode select and hue, saturation and brightness number entities per
  room.
- Refusal of profiles whose wheel channels already have an IKEA BILRESA
  control binding, and a Repairs warning when one is added later.
- Deployment through ha-deploy-kit (`scripts/deploy.sh`).
- Integration icon and logo, drawn after the KAJPLATS GU10 colour bulb.
