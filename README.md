# Home Or Away

Home Assistant integration that unlocks the front door when your Android phone
comes back, without relying on a GPS geofence to detect vertical movement.

Status: 0.5.0, not yet tried against real hardware. Keep **dry run** on at first.

## How it works

| State | Event | Next state |
|---|---|---|
| Home | Door opens while the phone is heard | Leaving? |
| Leaving? | Bluetooth and Wi-Fi both lost | Away, nearby |
| Leaving? | Time runs out (3 min) | Home |
| Away, nearby | Phone leaves the zone | Away |
| Away | Phone enters the zone | Away, nearby |
| Away or Away, nearby | Bluetooth heard | **Unlock**, then Leaving? |
| Away or Away, nearby | Wi-Fi connected for 10 min | Home |

The detailed state is shown in `sensor.home_or_away`. For automations there is
also `sensor.home_or_away_presence`:

| Presence | Detailed state |
|---|---|
| Home (`home`) | Home, Leaving? |
| Nearby (`nearby`) | Away, nearby |
| Away (`away`) | Away (needs phone location and zone) |

## Requirements

- Home Assistant 2025.3 or newer.
- At least one Bluetooth receiver HA can use, for example a Shelly Gen2 or
  newer with the Bluetooth scanner set to *Active* in the Shelly integration.
- The Home Assistant Companion app on Android.
- One or more door contact sensors (a lock's built-in door sensor works).
- A lock entity, if the integration is to unlock for you.

Before saving, setup lists the chosen devices, the number of Bluetooth
receivers and whether the phone is heard, so you can see what is active.

## Phone

1. *Settings → Companion app → Manage sensors → BLE Transmitter*: turn it on,
   and set advertise mode to *low latency*. Setup then lists the phone by name,
   so there is no UUID to copy.
2. Set the Home Assistant app's battery use to *Unrestricted*.
3. Allow location access all the time.

## Install

With HACS:

1. HACS → ⋮ → *Custom repositories*, add
   `https://github.com/ThomasHej/HomeOrAway` as type *Integration*.
2. Download **Home Or Away** and restart Home Assistant.
3. *Settings → Devices & services → Add integration → Home Or Away*.

Without HACS, copy `custom_components/home_or_away` into your HA
`config/custom_components` folder, restart, and do step 3.

Phone location and zone are optional and not needed to unlock. Without them
the state never goes from *Away, nearby* to *Away*.

The geofence is an ordinary zone: create one under *Settings → Areas, labels &
zones → Zones* and set its radius there. About 100 m is the smallest radius to
expect to work reliably.

Wi-Fi is optional. Use either a router-based `device_tracker` for the phone, or
the Companion app's Wi-Fi connection sensor together with your Wi-Fi name. Do
not use the Companion app's own device tracker here: it says `home` based on GPS.

## Unlocking

Either turn on *Unlock when coming home* and choose a lock, or leave it off and
use your own automation:

```yaml
alias: Unlock when coming home
triggers:
  - trigger: state
    entity_id: sensor.home_or_away_presence
    from: [nearby, away]
    to: home
conditions:
  - condition: state
    entity_id: sensor.home_or_away_presence
    attribute: arrived_by
    state: bluetooth
actions:
  - action: lock.unlock
    target:
      entity_id: lock.front_door
```

Keep both extra lines:

- `from` stops it running when Home Assistant restarts.
- `arrived_by` stops it unlocking when presence returns to Home only because
  the phone was on Wi-Fi for 10 minutes, which can happen outside the door.

**Dry run does not stop your own automation**: the sensor changes as normal.
The event `home_or_away_unlock` is an alternative trigger; it is only sent for
Bluetooth returns and not during dry run.

## Diagnostics card

On a dashboard: *Edit → Add card → Manual*, and paste:

```yaml
type: markdown
title: Home Or Away
content: |
  {% set s = 'sensor.home_or_away' %}
  {% set a = states[s].attributes if states[s] else {} %}
  {% macro ago(t) %}{{ relative_time(as_datetime(t)) ~ ' ago' if t else 'never' }}{% endmacro %}
  ## {{ state_translated(s) }}{{ ' (dry run)' if a.dry_run }}

  | Part | Now |
  |---|---|
  {% for name, value in (a.doors or {}).items() %}| Door: {{ name }} | {{ value }} |
  {% endfor %}| Lock | {{ a.lock_state or 'not used' }} |
  | Phone heard | {{ 'yes' if a.ble_heard else 'no' }} |
  | Signal (unlocks from) | {{ a.ble_signal if a.ble_signal is not none else '-' }} dBm ({{ a.ble_min_signal }}) |
  | Silent for (gone after) | {{ a.ble_silent_seconds if a.ble_silent_seconds is not none else '-' }} s ({{ a.ble_timeout_seconds }}) |
  | Heard by | {{ a.ble_receiver or '-' }} |
  | Bluetooth receivers | {{ a.bluetooth_receivers }} |
  | Phone transmitter | {{ a.phone_transmitter or 'unknown' }} |
  | Wi-Fi | {{ 'not used' if a.wifi_connected is none else 'connected' if a.wifi_connected else 'not connected' }} |
  | In zone | {{ 'unknown or not used' if a.inside_zone is none else 'yes' if a.inside_zone else 'no' }} |
  | Leaving time left | {{ a.leaving_seconds_left if a.leaving_seconds_left is not none else '-' }} s |
  | Door last opened | {{ ago(a.last_door_opened) }}: {{ a.last_door_result or '-' }} |
  | Last return | {{ ago(a.last_unlock) }} |
```

Times in seconds move in steps of 5.

## Verbose logging

Turn on *Verbose logging* in the integration's settings, then see *Settings →
System → Logs* and load the full log. Search for `home_or_away`.

## Testing

With dry run on, you get a notification where the door would have unlocked.

- Leave for 5 minutes and check that the state reaches *Away, nearby*.
- Walk back and note where you are when the notification arrives.
- Stay home for a few days and check that the state never leaves *Home* or
  *Leaving?*.

If it unlocks too early, raise the weakest signal that unlocks, for example to
-80 dBm. `ble_signal` on the sensor shows what is being heard.

## Limits

- A trip shorter than the Bluetooth timeout (60 s) is not noticed.
- If Bluetooth drops for that long while you are just outside, or just after
  you left, hearing it again unlocks the door.
- Anyone standing at the door with you gets in too.
- With *Turn BLE Transmitter off* enabled, a lost "turn on" message leaves you
  locked out. It is off by default.

## Tests

`python -m unittest discover tests`

The setup form tests in `tests_ha` need Linux:
`pip install pytest-homeassistant-custom-component`, then `python -m pytest tests_ha`.

## License

[MIT](LICENSE)
