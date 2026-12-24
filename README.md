<picture>
  <source media="(prefers-color-scheme: dark)" srcset="custom_components/ceiling_lights/brand/dark_logo.png">
  <img alt="Ceiling Lights" src="custom_components/ceiling_lights/brand/logo.png" height="64">
</picture>

# Ceiling Lights

A Home Assistant integration that turns an IKEA BILRESA scroll wheel into a
colour remote for a room full of colour bulbs, with an ambient colour effect
("Christmas mode"). You configure each room once in the UI, so there's no
per-room YAML to clone.

## What a room colour profile does

A **room colour profile** binds one BILRESA scroll wheel (all three channels)
to a list of lights:

- Scrolling changes brightness, hue or saturation of **all bulbs together**,
  in one light command.
- The profile remembers hue, saturation, brightness, on/off and white mode,
  and keeps them across Home Assistant restarts.
- Commands are coalesced while you scroll, then checked: a bulb that missed a
  command gets it once more (see [Coalescing and verification](#coalescing-and-verification)).
- A double press on channel 1 starts an ambient colour effect. It survives
  restarts, and switching it off puts every bulb back as it was.

Rooms are fully independent: each has its own state, tasks, effect and
snapshot.

## Requirements

- Home Assistant 2026.10 or newer.
- The [IKEA BILRESA](https://github.com/Vituhlos/ha-ikea-bilresa) integration
  (`ikea_bilresa`), which provides one event entity per wheel channel. Ceiling
  Lights only reads those public event entities; it doesn't change the BILRESA
  integration or its bindings.
- Colour-capable lights (HS colour and colour temperature).

## Installation

**HACS:** add this repository as a custom repository (type *Integration*),
install **Ceiling Lights**, then restart Home Assistant.

**Manual:** copy `custom_components/ceiling_lights` into your
`<config>/custom_components/` directory and restart Home Assistant.

## Configure a room

1. **Settings → Devices & services → Add integration → Ceiling Lights**, then
   **Submit**. This creates the integration entry once.
2. On the Ceiling Lights integration page, click **Add room colour profile**.
3. Fill in:
   - **Room name**: names the room's device and entities, e.g. `Lounge`.
   - **Scroll wheel**: the BILRESA wheel device. The list only shows devices
     with BILRESA event entities.
   - **Lights**: every bulb in the room.
   - **Wheel behaviour** (collapsed): the options below. The defaults match
     the usual wheel automation setup.
4. Submit. Repeat for each room.

To change a room later, open its profile on the integration page and choose
**Reconfigure**. Deleting a profile ends its effect, restores the bulbs and
removes its stored state.

## Channel mapping

| Channel | Rotate | Press |
| --- | --- | --- |
| 1 | Brightness ± step per notch. Scrolling up clamps to 0–100 %. Scrolling down clamps to floor–100 % and never switches off. Scrolling either way from off turns the lights on. | Toggle on/off. Turning on at 0 % brightness goes to 100 %. |
| 2 | Hue ± step per notch, wrapping at 360°. Leaving white mode with saturation below 20 % jumps to 70 %. | White reset |
| 3 | Saturation ± step per notch. Scrolling up from white mode starts at 30 %; otherwise it clamps to 0–100 %. | White reset |

Rotating channel 2 or 3 always leaves white mode, turns the lights on, and
raises 0 % brightness to 100 %. **White reset** switches to white mode at
100 % brightness, using the configured white colour temperature.

The output is one call to all bulbs: `light.turn_off` when off, otherwise
`light.turn_on` with `brightness_pct` plus either `color_temp_kelvin` (white
mode) or `hs_color`, always with the configured transition.

Channel roles are fixed in this version.

## Effect mode ("Christmas mode")

| Gesture on channel 1 | Off | Individual | Group |
| --- | --- | --- | --- |
| Double press | → Individual | → Off | → Off |
| Triple press | → Individual | → Group | → Individual |

While the effect runs, every other rotation and press is ignored.

- **Individual**: every bulb gets its own colour, in a repeating cycle of
  about 13 s. The first cycle starts by fading whatever is lit to dark over 1 s.
  1. All bulbs are dark for 1 s.
  2. Each bulb picks a random palette colour. Neighbours (the previous and
     next bulb in the lights list) never share a colour.
  3. All bulbs ramp up quickly to 100 % (1 s transition).
  4. For about 5 s each bulb changes brightness every 2 s on its own
     schedule, alternating dim (30–50 %) and bright (80–100 %) with a 1.5 s
     transition, so some bulbs are bright while others are dimmed. The
     schedules are evenly offset, so commands never go out together (with
     10 bulbs, one command every 0.2 s), which Thread networks handle well.
  5. Everything dims slowly to dark (5 s transition), and the cycle repeats
     with new colours.

  The order of the **Lights** list matters: put the bulbs in the order they
  sit on the ceiling, so neighbours in the list are neighbours in the room.
- **Group**: all bulbs together, random colour, 50–100 % brightness, 2.5 s
  transition, waiting 4–7 s between steps.
- **Palette** (HS, weighted): red (0, 100) ×2, green (120, 100) ×2,
  blue (240, 100), gold (45, 100).

Starting the effect from off takes a snapshot of every bulb: state,
brightness, HS colour, colour temperature and colour mode. Switching it off
restores each bulb with a 1 s transition. A bulb with no usable snapshot, or
a profile with no snapshot at all, goes to white at 100 %. The mode and
snapshot are stored, so a running effect resumes after a restart and can
still be restored afterwards.

The **Effect mode** select entity drives the same effect from dashboards and
automations.

## Options

| Option | Default | Range |
| --- | --- | --- |
| Brightness step per notch | 5 % | 1–50 % |
| Hue step per notch | 10° | 1–90° |
| Saturation step per notch | 8 % | 1–50 % |
| Lowest brightness when scrolling down | 5 % | 1–50 % |
| White colour temperature | 3600 K | 2000–6500 K |
| Transition | 0.1 s | 0–5 s |
| Verify delay | 0.4 s | 0.1–5 s |

## Entities

Each room profile gets a device named after the room, with these entities:

| Entity | Example ID | Notes |
| --- | --- | --- |
| Effect mode (select) | `select.lounge_effect_mode` | `off` / `individual` / `group` |
| Hue (number) | `number.lounge_hue` | 0–359° |
| Saturation (number) | `number.lounge_saturation` | 0–100 % |
| Brightness (number) | `number.lounge_brightness` | 0–100 %; 0 switches off |

Setting a number acts like the matching wheel channel landing on that value,
and is applied immediately. While the effect runs, the value is only stored
and takes effect on the next wheel output.

## Coalescing and verification

Wheel events arrive in batches and Matter bulbs report back one by one. The
profile updates its state on every gesture. Outbound commands are
latest-wins: gestures that arrive while a command is in flight collapse into
one follow-up command carrying the newest state.

Once the last gesture is *verify delay* old, every bulb is compared with the
intended output:

- on/off state;
- brightness within 3 %;
- in white mode, colour mode `color_temp` and within 50 K;
- otherwise, HS within 3° and 3 %.

Bulbs that don't match get the command once more, and only those bulbs. An
unavailable bulb gets that one retry plus a debug log entry, never a retry
loop.

A Matter command to an unresponsive bulb can take a minute to fail. The wheel
stops waiting for a command after 3 s, so one bad bulb never freezes the
wheel; the verify step then resends to it. Effect commands never wait at all:
each bulb has at most one command in flight plus the latest one queued, so a
bad bulb doesn't stall the animation or build up a backlog.

## Conflicts with BILRESA control bindings

A room profile owns all three channels of its wheel, so a channel should not
also have an IKEA BILRESA *control binding*:

- **Adding or reconfiguring** a profile is refused while any channel of the
  chosen wheel has a binding.
- If a binding is **added later**, a Repairs warning names the room and the
  channels. It clears by itself once the binding is deleted.
- A wheel can belong to only one room profile.

The BILRESA event entities, automation triggers and the
`ikea_bilresa_event` bus event keep working as before, so your other
automations are unaffected.

## Migrating from a YAML automation package

If each room currently has `input_number` / `input_boolean` / `input_select`
helpers plus wheel and effect automations, migrate like this:

1. Install Ceiling Lights and add one room colour profile per room, using
   that room's wheel and bulbs. If you changed any step sizes, the white
   temperature or the transition in YAML, set the same values under *Wheel
   behaviour*.
2. Switch any running effect off first (set the old effect `input_select` to
   `off`), so the bulbs are back to normal.
3. Disable the old automations (wheel, effect loop and effect toggle) and
   test the wheel in each room.
4. Point dashboards and automations at the new entities:

   | YAML helper | Ceiling Lights entity |
   | --- | --- |
   | `input_select.<room>_christmas_mode` | `select.<room>_effect_mode` |
   | `input_number.<room>_ceiling_hue` | `number.<room>_hue` |
   | `input_number.<room>_ceiling_saturation` | `number.<room>_saturation` |
   | `input_number.<room>_ceiling_brightness` | `number.<room>_brightness` |
   | `input_boolean.<room>_ceiling_intended_on` | the brightness number (0 = off); not exposed separately |
   | `input_boolean.<room>_ceiling_white_mode` | internal; press channel 2 or 3 for white |
   | `scene.<room>_christmas_before_state` | internal snapshot, now kept across restarts |

5. Delete the package file and restart Home Assistant.

Differences from a typical YAML setup:

- The pre-effect snapshot is stored, so switching the effect off after a
  restart restores the bulbs. A `scene.create` snapshot is lost on restart,
  which made the YAML version fall back to white.
- One failed light call doesn't stop the effect loop.
- Individual mode is a different animation: a repeating on, flicker and dim
  cycle with no two neighbouring bulbs in the same colour, instead of
  recolouring one random bulb at a time.
- Starting values come from storage, not from `initial:`. A new profile
  starts at hue 27°, saturation 42 %, brightness 100 %, on, white.
- Brightness 0 % can only be set through the number entity. From there,
  scrolling channel 1 down goes to the floor and switches on, where the YAML
  version stayed off.

### Worked example

A lounge with one wheel and four bulbs. The BILRESA integration exposes the
wheel as `event.lounge_wheel_channel_1`, `_2` and `_3` on the device
*Lounge wheel*.

Profile settings:

| Field | Value |
| --- | --- |
| Room name | `Lounge` |
| Scroll wheel | `Lounge wheel` |
| Lights | `light.lounge_bulb_1`, `light.lounge_bulb_2`, `light.lounge_bulb_3`, `light.lounge_bulb_4` |
| Wheel behaviour | defaults |

What happens:

- Scrolling channel 1 down three notches from 100 % sends one call:
  `light.turn_on` to all four bulbs with `brightness_pct: 85`,
  `color_temp_kelvin: 3600` and `transition: 0.1`.
- Scrolling channel 2 up one notch leaves white mode. Saturation 42 % stays
  (it isn't below 20 %), and the bulbs get `hs_color: [37, 42]`.
- Double pressing channel 1 snapshots the four bulbs and starts the
  individual effect: they fade to dark, light up in four colours (bulbs 1
  and 2, 2 and 3, and 3 and 4 always differ), flicker, dim and repeat.
  Double pressing again restores them.

Starting the effect from an automation:

```yaml
automation:
  - alias: Lounge effect at sunset in December
    triggers:
      - trigger: sun
        event: sunset
    conditions:
      - condition: template
        value_template: "{{ now().month == 12 }}"
    actions:
      - action: select.select_option
        target:
          entity_id: select.lounge_effect_mode
        data:
          option: group
```

## Known limitations

- Channel roles are fixed: 1 = brightness, 2 = hue, 3 = saturation.
- Only BILRESA scroll wheels through the `ikea_bilresa` integration are
  supported. The dual button isn't.
- Adding, changing or deleting a room profile reloads all room profiles. A
  running effect in another room continues, but its individual sequence
  starts over.
- There is no combined light entity for a room; use the select and number
  entities, or a light group.
- A single press on the wheel waits for the BILRESA integration's multi-press
  window before it is reported, as it did with YAML triggers.

## Deploying from a checkout

`scripts/deploy.sh` deploys the integration with
[ha-deploy-kit](https://pypi.org/project/ha-deploy-kit/). It copies only
changed files over SSH and raises a *Restart required* Repairs issue; it
never restarts Home Assistant by itself.

1. Copy `.env.example` to `.env` and fill in `TARGET`, `HA_BASE_URL` and
   `HA_TOKEN`.
2. Preview with `scripts/deploy.sh --check`.
3. Deploy with `scripts/deploy.sh`. When the backend changed, a *Restart
   required* Repairs issue appears; open it and press **Submit** to restart
   Home Assistant. Nothing restarts until you submit.

## Development

```sh
python3.14 -m venv .venv-ha
.venv-ha/bin/pip install -r requirements-ha-test.txt
.venv-ha/bin/python -m pytest
.venv-ha/bin/ruff check . && .venv-ha/bin/ruff format --check .
```

The icon is drawn after the IKEA KAJPLATS GU10 colour bulb, hanging from the
ceiling. Its SVG source is `assets/brand/icon.svg`; Home Assistant serves the
rendered PNGs from `custom_components/ceiling_lights/brand`.

`core/` holds the Home Assistant-free logic: the profile rules, effect steps
and the room controller. Tests inject a hand-advanced clock and a seeded
random source, so timing and effects are reproducible.
