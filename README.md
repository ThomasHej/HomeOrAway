# Home Or Away

Home Assistant integration that unlocks the front door when your Android phone
comes back, without relying on a GPS geofence to detect vertical movement.

## Why this exists

I wanted my Yale Doorman to open reliably when I come home. Yale's geofencing
does a fair job, but it fails if you leave and stay inside the zone, and the
zone could not be changed. I live in a high-rise with a supermarket 25 floors
below my apartment, so that never worked.

I tried Wi-Fi as the trigger, but it was not stable. The phone often
disconnected to save power, and on the way back it connected with an
uncomfortable delay.

I ended up using the Bluetooth signal the phone can send (*BLE Transmitter* in
the Home Assistant app). Many things can receive it: the Raspberry Pi my system
runs on, any Shelly relay with Bluetooth, dedicated Bluetooth hardware and so
on. In low power mode the battery cost is small (I estimate at most about 0.5%
a day), which I find fully acceptable. The Bluetooth chip does the sending, so
it carries on while the phone sleeps.

Even Bluetooth drops out now and then, so this is how it stays stable:

- **The door tells when to look for you leaving.** If the signal disappears for
  just 10 seconds, starting within a minute of the door opening, you are
  *Nearby*.
- **Without the door it takes much longer.** The signal must be gone for 2
  minutes, or for 30 seconds if the phone also left the Wi-Fi.
- **Nearby becomes Away** when you leave the zone. If the phone's location is
  unknown, 10 minutes of silence does it instead.
- **Coming back**, the zone or Wi-Fi makes you *Nearby*. The moment your phone's
  Bluetooth is heard you are *Home*, that status is held for 60 seconds, and the
  door unlocks if you had really been away.

For me it has been very reliable. Every user can add their own phone. Only
Android phones are supported for now; iPhone support is something for later.

Version 2.0. Keep **dry run** on while you try it out.

Measured in one home with Shelly receivers: leaving was noticed 14–16 s after
the door opened, and a return 4–8 s before the door was opened from outside.
Your building and receivers will give other numbers.

## Contents

- [Requirements](#requirements)
- [Install](#install)
- [Set up the phone](#set-up-the-phone)
- [Settings](#settings)
- [Presence sensor](#presence-sensor)
- [Unlocking](#unlocking)
- [Diagnostics card](#diagnostics-card)
- [How it works](#how-it-works)
- [Testing and troubleshooting](#testing-and-troubleshooting)
- [Limits](#limits)

## Requirements

- Home Assistant 2025.4 or newer.
- An Android phone for each person.
- At least one Bluetooth receiver HA can use, for example a Shelly Gen2 or
  newer with the Bluetooth scanner set to *Active* in the Shelly integration.
- The Home Assistant Companion app on the phone.
- One or more door contact sensors (a lock's built-in door sensor works).
- A lock entity, if the integration is to unlock for you.

Before saving, setup lists the chosen devices, the number of Bluetooth
receivers and whether the phone is heard, so you can see what is active.

## Install

With HACS:

1. HACS → ⋮ → *Custom repositories*, add
   `https://github.com/ThomasHej/HomeOrAway` as type *Integration*.
2. Download **Home Or Away** and restart Home Assistant.
3. *Settings → Devices & services → Add integration → Home Or Away*.
4. On the integration, press **Add person** for each user.

Without HACS, copy `custom_components/home_or_away` into your HA
`config/custom_components` folder, restart, and do step 3.

## Set up the phone

1. *Settings → Companion app → Manage sensors → BLE Transmitter*: turn it on,
   and set advertise mode to *low latency* to be heard fastest (*low power* uses
   less battery and has also worked well). Setup then lists the phone by name, so
   there is no UUID to copy.
2. Set the Home Assistant app's battery use to *Unrestricted*.
3. Allow location access all the time.

## Settings

**Each Home Assistant user has one set of settings.** An administrator adds
them: *Settings → Devices & services → Home Or Away → Add person*. Choose the
user first; the next page is filled in from that user's phone (found through the
Person linked to the user). Change them later with the cog next to the name, or
through the *Settings* link on the diagnostics card.

To **delete** someone's setup, use the menu (⋮) next to the name and choose
*Delete*. Their sensor is removed; other people are not affected.

With two people, **either one opening the door** counts for both. If the other
person is at home and their phone goes quiet for 30 s or more just after, it
unlocks the door when heard again.

### Devices

| Setting | What it does |
|---|---|
| Door sensor(s) | Opening any of them starts the door watch. A lock's built-in sensor works. |
| Lock | The lock to unlock. Needed only for *Unlock when coming home*. |
| Unlock when coming home | Off: use your own automation instead. |
| Phone | Whose beacon to listen for. |
| Phone location and zone | Both optional. Decide *Away* by where you are instead of by time. The tracker must report a position. |
| Wi-Fi entity and name | Optional. A dropped Wi-Fi shortens the wait. It never unlocks. |
| Notify service | Where messages go. |

Phone location and zone are optional and not needed to unlock. Without them
*Away* only comes from 10 minutes of silence.

The geofence is an ordinary zone: create one under *Settings → Areas, labels &
zones → Zones* and set its radius there. About 100 m is the smallest radius to
expect to work reliably.

Wi-Fi is optional. Use either a router-based `device_tracker` for the phone, or
the Companion app's Wi-Fi connection sensor together with your Wi-Fi name. Do
not use the Companion app's own device tracker here: it says `home` based on GPS.

### Times

| Setting | Default | Lower | Higher |
|---|---|---|---|
| Door watch | 60 s | You must get out of range sooner | Covers a slow lift, but indoor dropouts after using the door count longer |
| Quick leave: silence | 10 s | Faster, more false "Nearby" from brief dropouts | Slower, steadier |
| Slow leave: silence | 120 s | Notices leaving without a door event sooner | Ignores longer dropouts, such as a sleeping phone |
| Silence with Wi-Fi lost or outside zone | 30 s | Faster | Steadier |
| Shortest absence that unlocks | 30 s | Short dropouts may unlock the door | A quick trip back does not unlock |
| Door opening remembered for | 300 s | Fewer unwanted unlocks | Covers lingering between the door and going out of range |
| Away without location: silence | 600 s | *Away* sooner | A long errand in the building stays *Nearby* |

An example with the defaults: you open the door at 12:00:00, walk out, and the
phone is last heard at 12:00:20. At 12:00:30 you are *Nearby*. When it is heard
again after 12:00:50 the door unlocks; before that you are just *Home* again.

A long silence is not proof that you left. If your *Presence* changes while you
are at home, raise the silence settings. *Verbose logging* shows the gaps.

### Other

| Setting | What it does |
|---|---|
| Signal strength needed to count as home | -100 accepts any strength; -80 requires a stronger signal. Does not affect leaving. |
| Dry run | Notifies instead of unlocking. It does not stop your own automations. |
| Turn BLE Transmitter off | Saves some battery outside the zone. If the "turn on" message is missed when you come back, unlocking will not work. The phone is asked as soon as it is in the zone or on your Wi-Fi, and up to 10 times until it is heard. |
| Verbose logging | Writes events and signal strength to the Home Assistant log. |

## Presence sensor

Each user gets one sensor, named after the person:
`sensor.thomas_presence` ("Thomas presence"), with the value Home, Nearby or
Away. Use it in automations and on dashboards. Its attributes hold the
diagnostics shown by the card.

To show each person's presence on a dashboard, add an *Entities* card:

```yaml
type: entities
entities:
  - entity: sensor.thomas_presence
    name: Thomas
  - entity: sensor.peter_presence
    name: Peter
```

## Unlocking

Either turn on *Unlock when coming home* and choose a lock, or leave it off and
use your own automation:

```yaml
alias: Unlock when coming home
triggers:
  - trigger: state
    entity_id: sensor.thomas_presence
    from: [nearby, away]
    to: home
conditions:
  - condition: state
    entity_id: sensor.thomas_presence
    attribute: arrived_by
    state: bluetooth
actions:
  - action: lock.unlock
    target:
      entity_id: lock.front_door
```

Keep both extra lines:

- `from` stops it running when Home Assistant restarts.
- `arrived_by` stops it unlocking when there was no real departure, such as a
  short dropout while you were at home (see [When coming Home unlocks](#when-coming-home-unlocks)).

**Dry run does not stop your own automation**: the sensor changes as normal.
The event `home_or_away_unlock` is an alternative trigger; it is only sent for
Bluetooth returns and not during dry run.

### When coming Home unlocks

Becoming *Home* and unlocking are not the same. The door unlocks only if **both**
are true:

1. At least 30 s passed since the phone was last heard before it left.
2. It was a real departure: the door was opened in the 5 minutes before the
   phone went silent (or up to 30 s after), **or** you went outside the zone.

| Example | Result |
|---|---|
| Open door, walk out, return after 10 minutes | Unlocks |
| Open door for a delivery, phone silent for 15 s | Home again, no unlock |
| Phone sleeps at night for 5 minutes | Nearby, then Home, no unlock |
| Leave without the door sensor reporting, stay in the zone | Home again, no unlock |
| Same, but you go outside the zone | Unlocks |

## Diagnostics card

On a dashboard: *Edit → Add card*, search for **Home Or Away Diagnostics**.
Reload the browser (or restart the app) if it is not listed after an update.
In YAML it is `type: custom:home-or-away-diagnostics`.

Choose the user at the top of the card; it starts with yourself. The card is in
English and has these sections:

- **Current status**: Home, Nearby or Away, and since when.
- **Door**: each door, when it was last opened, and the lock.
- **Bluetooth**: whether the phone's transmitter is on, whether it is heard, by
  which receiver, the signal strength, and for how long it has been heard or
  silent.
- **Wi-Fi** and **Zone**, each with how long it has been so.
- **Detection of leaving** (when Home): the countdown after the door opens and
  how long the phone has been silent.
- **Detection of going away** (when Nearby): what would change it to Away.
- **Detection of returning** (when Nearby or Away): zone, Wi-Fi and Bluetooth,
  and whether the door will unlock.

The signal strength is updated at most every 30 seconds, to spare the database.

The card and Home Assistant's activity log say **why** presence last changed.

The activity log also times what happens when you come home: when the unlock was
sent and how long the lock took to report it, when the door opened, when the
phone was asked to turn its transmitter on or off and when it answered, and when
the phone's position moved into or out of the zone.

The *Door unlocked* message is sent when the lock reports unlocked or the door
opens, whichever comes first. Some locks report up to half a minute late. If
neither happens within 90 seconds, you are told that the lock has not confirmed.

*Details* opens Home Assistant's own dialog for that entity, with its history.

## How it works

There are three states: **Home**, **Nearby** (your phone is gone, but you are
still in the area) and **Away**.

```mermaid
stateDiagram-v2
    direction LR
    [*] --> Home
    Home --> Nearby : phone silent (10, 30 or 120 s)
    Home --> Away : silent 30 s, outside zone, no home Wi-Fi
    Nearby --> Away : outside zone, or silent 10 min with location unknown
    Away --> Nearby : back in zone, or Wi-Fi connects
    Nearby --> Home : Bluetooth heard
    Away --> Home : Bluetooth heard
```

Words used below (times are the defaults and can be changed):

| Word | Meaning |
|---|---|
| Heard | A Bluetooth receiver picked up the phone within the last 10 s |
| Silent 30 s | Not heard by any receiver for 30 s |
| Door opened + silent 10 s | The silence **started** within 60 s of the door opening and has lasted 10 s. Meanwhile the card shows *Leaving?* and the sensor still says *Home* |
| Wi-Fi dropped | The phone **was** on your home Wi-Fi and then left it, around the time it went silent |
| Outside zone | The phone has reported a location outside the zone since it was last heard. An older one does not count |
| Strong enough | At or above *Signal strength needed to count as home* |

### Rules by setup

Open the table that matches what you have set up.

<details>
<summary><b>Bluetooth only</b></summary>

| From | What happens | To |
|---|---|---|
| Home | Door opened + silent 10 s | **Nearby** |
| Home | Door opened, no 10 s silence starting within 60 s | Home |
| Home | Silent 120 s, door or not | **Nearby** |
| Home | Silent for less than 120 s without a door opening | Home |
| Nearby | Heard, strong enough | **Home** |
| Nearby | Heard, too weak | Nearby |
| Nearby | Silent 10 min | **Away** |
| Away | Heard, strong enough | **Home** |

</details>

<details>
<summary><b>Bluetooth and Wi-Fi</b></summary>

| From | What happens | To |
|---|---|---|
| Home | Door opened + silent 10 s (even if still on Wi-Fi) | **Nearby** |
| Home | Wi-Fi dropped + silent 30 s | **Nearby** |
| Home | Silent 120 s (even if still on Wi-Fi) | **Nearby** |
| Home | Wi-Fi dropped, but Bluetooth still heard | Home |
| Nearby | Heard, strong enough | **Home** |
| Nearby | Wi-Fi connects, Bluetooth not heard | Nearby |
| Nearby | Silent 10 min, and not on home Wi-Fi | **Away** |
| Away | Heard, strong enough | **Home** |
| Away | Wi-Fi connects | **Nearby** |

</details>

<details>
<summary><b>Bluetooth, Wi-Fi and zone</b></summary>

| From | What happens | To |
|---|---|---|
| Home | Silent 30 s + not on Wi-Fi + outside zone | **Away** |
| Home | Door opened + silent 10 s | **Nearby** |
| Home | Wi-Fi dropped + silent 30 s, inside zone | **Nearby** |
| Home | Silent 120 s, inside zone or still on Wi-Fi | **Nearby** |
| Home | Outside zone, but Bluetooth still heard (GPS error) | Home |
| Nearby | Outside zone + not on Wi-Fi + silent 30 s | **Away** |
| Nearby | Heard, strong enough | **Home** |
| Away | Back inside the zone, or Wi-Fi connects | **Nearby** |
| Away | Heard, strong enough | **Home** |

</details>

<details>
<summary><b>Bluetooth and zone</b></summary>

| From | What happens | To |
|---|---|---|
| Home | Silent 30 s + outside zone | **Away** |
| Home | Door opened + silent 10 s | **Nearby** |
| Home | Silent 120 s, inside zone | **Nearby** |
| Home | Outside zone, but Bluetooth still heard (GPS error) | Home |
| Nearby | Outside zone + silent 30 s | **Away** |
| Nearby | Heard, strong enough | **Home** |
| Away | Back inside the zone | **Nearby** |
| Away | Heard, strong enough | **Home** |

</details>

Without a zone, or while the phone reports no position, *Away* comes from 10
minutes of silence (tables 1 and 2). With a known position inside the zone you
stay *Nearby* however long the silence is.

### Keeping presence steady

- **Home after coming back** is kept for 60 seconds, whatever happens. Leaving
  again right away shows when those seconds have passed.
- **The zone** must give the same new answer for 60 seconds before it counts,
  so a GPS position jumping across the border changes nothing.
- **Leaving through the door** is not delayed.

Both times can be changed in the settings: *Stay Home at least* and *Ignore
zone jumps shorter than*. 0 turns the stickiness off.

## Testing and troubleshooting

With dry run on, you get a notification where the door would have unlocked.

- Open the door, walk away and check that the state reaches *Nearby*, and
  *Away* when you leave the zone.
- Walk back after at least 30 s and note where you are when the notification arrives.
- Stay home for a few days and check that the state never leaves *Home* or
  *Leaving?*. The card and the activity log say why it changed, if it does.

If it unlocks too early, raise the signal strength needed to count as home, for
example to -80 dBm. `ble_signal` on the sensor shows what is being heard.

### Verbose logging

Turn on *Verbose logging* in the integration's settings, then see *Settings →
System → Logs* and load the full log. Search for `home_or_away`.

## Limits

- A dropout of 30 s or more right after you use the door unlocks it when the
  phone is heard again.
- Anyone standing at the door with you gets in too.
- The phone's Bluetooth signal is fixed and not encrypted. Someone who records it
  near you can replay it at your door while you are away, and the door will
  unlock. While you are *Away*, a signal is ignored for 2 minutes after the phone
  reports a position outside the zone (unless it is on your Wi-Fi). That makes
  this harder, not impossible.
- With *Turn BLE Transmitter off* enabled, if the "turn on" message is missed
  when you come back into the zone, unlocking will not work. It is off by default.

## Development

`python -m unittest discover tests`

The setup form tests in `tests_ha` need Linux:
`pip install pytest-homeassistant-custom-component`, then `python -m pytest tests_ha`.

## License

[MIT](LICENSE)
