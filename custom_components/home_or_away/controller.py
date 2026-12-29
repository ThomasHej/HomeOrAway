"""Feeds Home Assistant inputs into the state machine and acts on the result."""

from __future__ import annotations

from datetime import timedelta
import logging
import time
from uuid import UUID

from homeassistant.components import bluetooth
from homeassistant.components.zone import in_zone
from homeassistant.config_entries import ConfigSubentry
from homeassistant.core import Event, HomeAssistant, State, callback
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import (
    async_call_later,
    async_track_state_change_event,
    async_track_state_report_event,
    async_track_time_interval,
)
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
from homeassistant.util.location import distance

from .beacon import APPLE_ID, is_beacon, last_heard, transmitters
from .const import (
    CONF_AWAY_AFTER,
    CONF_HOME_HOLD,
    CONF_ZONE_DELAY,
    CONF_BEACON,
    CONF_DOOR_MEMORY,
    CONF_DOOR_SILENCE,
    CONF_DOOR_WATCH,
    CONF_MIN_AWAY,
    CONF_SILENCE,
    CONF_WIFI_SILENCE,
    CONF_DOOR,
    CONF_DRY_RUN,
    CONF_LOCK,
    CONF_MIN_RSSI,
    CONF_NOTIFY,
    CONF_SSID,
    CONF_TRACKER,
    CONF_TRANSMITTER,
    CONF_USER,
    CONF_UNLOCK,
    CONF_VERBOSE,
    CONF_WIFI,
    CONF_ZONE,
    DEFAULTS,
    DOMAIN,
    EVENT_NOTE,
    EVENT_UNLOCK,
)
from .machine import AWAY, HOME, LEAVING, PRESENCE, Machine, Timing
from .past import last_opened, unchanged_since
from .phone_check import PhoneCheck

_LOGGER = logging.getLogger(__name__)
# The entries that have asked for verbose logging.
_VERBOSE: set[str] = set()

SIGNAL_UPDATE = f"{DOMAIN}_update"
# How long we wait for the lock to report that it opened.
LOCK_WAIT = 90
# Asking a sleeping phone to transmit is repeated, in seconds and times.
TRANSMITTER_RETRY = 20
TRANSMITTER_TRIES = 10
# Values that change all the time are published at most this often.
LIVE_INTERVAL = 30
LIVE = ("ble_signal", "ble_receiver", "bluetooth_receivers")


class _Named(logging.LoggerAdapter):
    """Say whose phone a log line is about."""

    def process(self, msg, kwargs):
        return f"[{self.extra['name']}] {msg}", kwargs


class Controller:
    def __init__(self, hass: HomeAssistant, subentry: ConfigSubentry) -> None:
        self.hass = hass
        self.name = subentry.title
        self.entry_id = subentry.subentry_id
        self.signal = f"{SIGNAL_UPDATE}_{subentry.subentry_id}"
        self._log = _Named(_LOGGER, {"name": subentry.title})
        self.conf = {**DEFAULTS, **subentry.data}
        self._beacon = UUID(self.conf[CONF_BEACON]).bytes
        self._doors: list[str] = self.conf[CONF_DOOR]
        self._store: Store[dict] = Store(hass, 1, f"{DOMAIN}.{subentry.subentry_id}")
        self._unsubs: list = []
        self.machine: Machine
        self.ble_present = False
        self.rssi: int | None = None
        self.wifi: bool | None = None
        self.inside: bool | None = None
        self._heard_at: float | None = None
        self.last_unlock: str | None = None
        self._published: tuple | None = None
        self._shown: tuple | None = None
        self._heard: bluetooth.BluetoothServiceInfoBleak | None = None
        self._logged: dict = {}
        self._next_signal_log = 0.0
        self.last_door: str | None = None
        # When presence last changed. Kept across restarts.
        self.since: str | None = None
        self.reason: str | None = None
        # Set when presence changes, until the sensor has told the logbook.
        self.unreported: str | None = None
        self._leaving_until: str | None = None
        # The last known answer to "inside the zone?" and when it began.
        self._zone_inside: bool | None = None
        self._zone_since: str | None = None
        # The same for "connected to the home Wi-Fi?".
        self._wifi_known: bool | None = None
        self._wifi_since: str | None = None
        self._heard_since: str | None = None
        # Machine times and the same as timestamps.
        self._times: dict[str, tuple[float, str]] = {}
        # (when last heard on the monotonic clock, the same as a timestamp)
        self._silent_since: tuple[float, str] | None = None
        self.last_door_result: str | None = None
        self.phone_check: PhoneCheck
        # Set by the sensor, so that log entries can belong to it.
        self.entity_id: str | None = None
        # When things were asked for, to say how long the answer took.
        self._unlock_sent: float | None = None
        self._opened_first = False
        self._unlock_timeout = None
        self._transmitter_asked: tuple[str, float] | None = None
        self._came_home: float | None = None
        self._transmitter_on = True
        self._transmitter_tries = 0
        self._transmitter_retry_at = 0.0
        # The phone's BLE Transmitter sensor, once it has been found.
        self._phone_entity: str | None = None
        self._phone_search_at = 0.0
        # When the phone last reported a position, on the monotonic clock.
        self._position_at: float | None = None
        self._blocked = False
        self._live_at = 0.0

    async def async_start(self) -> None:
        # HA only records warnings by default, so verbose mode lowers our level.
        if self.conf[CONF_VERBOSE]:
            _VERBOSE.add(self.entry_id)
            _LOGGER.setLevel(logging.DEBUG)
        self.phone_check = PhoneCheck(
            self.hass,
            self.conf.get(CONF_NOTIFY),
            [
                entity_id
                for entity_id in (
                    self.conf.get(CONF_WIFI),
                    self.conf.get(CONF_TRACKER),
                )
                if entity_id
            ],
            self.signal,
        )
        saved = await self._store.async_load() or {}
        now = time.monotonic()
        self.machine = Machine(
            Timing(
                door_watch=self.conf[CONF_DOOR_WATCH],
                door_silence=self.conf[CONF_DOOR_SILENCE],
                silence=self.conf[CONF_SILENCE],
                wifi_silence=self.conf[CONF_WIFI_SILENCE],
                min_away=self.conf[CONF_MIN_AWAY],
                door_memory=self.conf[CONF_DOOR_MEMORY],
                away_after=self.conf[CONF_AWAY_AFTER],
                home_hold=self.conf[CONF_HOME_HOLD],
                zone_delay=self.conf[CONF_ZONE_DELAY],
            ),
            saved.get("state", HOME),
            now,
            saved.get("armed", False),
        )
        self.last_unlock = saved.get("last_unlock")
        self.reason = saved.get("reason")
        self.since = saved.get("since") or dt_util.utcnow().isoformat()
        try:
            await self._read_history()
        except Exception:  # only for display, so never a reason not to start
            self._log.exception("Could not read the history")

        self._unsubs.append(
            async_track_state_change_event(
                self.hass, self._doors, self._door_changed
            )
        )
        if wifi := self.conf.get(CONF_WIFI):
            self._unsubs.append(
                async_track_state_change_event(self.hass, [wifi], self._input_changed)
            )
        if tracker := self.conf.get(CONF_TRACKER):
            # Also the same position sent again.
            for track in (
                async_track_state_change_event,
                async_track_state_report_event,
            ):
                self._unsubs.append(
                    track(self.hass, [tracker], self._position_reported)
                )
        if lock := self.conf.get(CONF_LOCK):
            self._unsubs.append(
                async_track_state_change_event(self.hass, [lock], self._lock_changed)
            )
        self._unsubs.append(
            bluetooth.async_register_callback(
                self.hass,
                self._advertisement,
                bluetooth.BluetoothCallbackMatcher(
                    manufacturer_id=APPLE_ID, connectable=False
                ),
                bluetooth.BluetoothScanningMode.PASSIVE,
            )
        )
        self._unsubs.append(
            async_track_time_interval(
                self.hass, self._tick, timedelta(seconds=1)
            )
        )
        # Whatever it was told before a restart, the phone must be heard.
        self._ask_transmitter(True)
        self._log.debug(
            "Started in state %s, dry run %s",
            self.machine.state,
            self.conf[CONF_DRY_RUN],
        )

    async def _read_history(self) -> None:
        # HA forgets when entities last changed at a restart; its history
        # does not. Reading it also follows a change of door or tracker.
        if opened := await last_opened(self.hass, self._doors):
            self.last_door = opened.isoformat()
        if wifi := self.conf.get(CONF_WIFI):
            self._wifi_known, since = await unchanged_since(
                self.hass, wifi, lambda state: self._wifi_means(state.state)
            )
            self._wifi_since = since.isoformat() if since else None
        if (tracker := self.conf.get(CONF_TRACKER)) and self.conf.get(CONF_ZONE):
            self._zone_inside, since = await unchanged_since(
                self.hass, tracker, self._inside_means
            )
            self._zone_since = since.isoformat() if since else None

    async def async_remove(self) -> None:
        """Forget a deleted person."""
        await self._store.async_remove()

    @callback
    def async_stop(self) -> None:
        self.phone_check.stop()
        self._stop_waiting_for_lock()
        _VERBOSE.discard(self.entry_id)
        if not _VERBOSE:
            _LOGGER.setLevel(logging.NOTSET)
        while self._unsubs:
            self._unsubs.pop()()
        # Never leave the phone silent with nothing left to wake it.
        self._ask_transmitter(True)

    def _read_ble(self, now: float) -> None:
        # HA does not call back for repeated identical advertisements, so
        # presence comes from the time each one was last heard.
        newest = self._heard = last_heard(self.hass, self.conf[CONF_BEACON])
        self._heard_at = newest.time if newest else None
        self.ble_present = (
            newest is not None and now - newest.time < self.conf[CONF_DOOR_SILENCE]
        )
        self.rssi = newest.rssi if self.ble_present else None

    def _read_wifi(self) -> bool | None:
        if not (entity_id := self.conf.get(CONF_WIFI)):
            return None
        if (state := self.hass.states.get(entity_id)) is None:
            return None
        return self._wifi_means(state.state)

    def _wifi_means(self, value: str) -> bool | None:
        """Whether this state of the Wi-Fi entity means connected at home."""
        # Unknown is not the same as disconnected.
        if value in ("unknown", "unavailable", ""):
            return None
        if ssid := self.conf.get(CONF_SSID):
            return value == ssid
        return value in ("home", "on")

    def _read_inside(self) -> bool | None:
        if not (tracker_id := self.conf.get(CONF_TRACKER)):
            return None
        if (tracker := self.hass.states.get(tracker_id)) is None:
            return None
        return self._inside_means(tracker)

    def _inside_means(self, tracker: State) -> bool | None:
        """Whether this state of the tracker is inside the chosen zone."""
        if not (zone_id := self.conf.get(CONF_ZONE)):
            return None
        if (zone := self.hass.states.get(zone_id)) is None:
            return None
        latitude = tracker.attributes.get("latitude")
        longitude = tracker.attributes.get("longitude")
        if latitude is None or longitude is None:
            return None
        return in_zone(
            zone, latitude, longitude, tracker.attributes.get("gps_accuracy", 0)
        )

    @callback
    def _door_changed(self, event: Event) -> None:
        old, new = event.data["old_state"], event.data["new_state"]
        if old is None or new is None or (old.state, new.state) != ("off", "on"):
            return
        now = time.monotonic()
        if self._came_home is not None and now - self._came_home <= LOCK_WAIT:
            self._note(
                f"{self._describe(event.data['entity_id'])[0]} opened "
                f"{now - self._came_home:.0f} s after coming Home"
            )
            self._came_home = None
        if self._unlock_sent is not None and not self._opened_first:
            # An open door is unlocked, however late the lock's own report is.
            self._opened_first = True
            self._note(
                f"The door opened {now - self._unlock_sent:.0f} s after the unlock "
                "was sent, before the lock reported unlocked"
            )
            self.hass.async_create_task(self._async_notify("Door unlocked"))
        self._read_ble(now)
        if self._heard_at is not None:
            self.machine.last_heard = max(self.machine.last_heard, self._heard_at)
        self.machine.door_opened(now)
        self.last_door = dt_util.utcnow().isoformat()
        if self.machine.state == LEAVING:
            self.last_door_result = "leaving timer started"
            self._leaving_until = (
                dt_util.utcnow() + timedelta(seconds=self.conf[CONF_DOOR_WATCH])
            ).isoformat()
        elif self.machine.state == HOME:
            self.last_door_result = "ignored, phone not heard"
        else:
            self.last_door_result = "ignored, already away"
        self._log.debug(
            "Door %s opened: %s", event.data["entity_id"], self.last_door_result
        )
        self._evaluate()

    @callback
    def _position_reported(self, event: Event) -> None:
        # At a restart HA writes the old position again. That is not a report,
        # and is recognised by there being no position before it.
        old = event.data.get("old_state")
        if "old_state" not in event.data or (
            old is not None and old.attributes.get("latitude") is not None
        ):
            self._position_at = time.monotonic()
        self._evaluate()

    def _transmitter(self, now: float) -> str | None:
        """The phone's BLE Transmitter sensor, which may load after us."""
        if self._phone_entity is None and now >= self._phone_search_at:
            self._phone_search_at = now + LIVE_INTERVAL
            if phone := transmitters(self.hass).get(self.conf[CONF_BEACON].lower()):
                self._phone_entity = phone.entity_id
                self.phone_check.add(phone.entity_id)
                self._unsubs.append(
                    async_track_state_change_event(
                        self.hass, [phone.entity_id], self._transmitter_changed
                    )
                )
        return self._phone_entity

    @callback
    def _input_changed(self, event: Event) -> None:
        self._evaluate()

    @callback
    def _advertisement(
        self,
        info: bluetooth.BluetoothServiceInfoBleak,
        change: bluetooth.BluetoothChange,
    ) -> None:
        if is_beacon(info, self._beacon):
            self._evaluate()

    @callback
    def _tick(self, _now) -> None:
        self._evaluate()

    @callback
    def _evaluate(self) -> None:
        now = time.monotonic()
        self._read_ble(now)
        self.wifi = self._read_wifi()
        self.inside = self._read_inside()
        before = self.machine.state
        unlock = self.machine.update(
            now,
            heard_at=self._heard_at,
            strong=self.rssi is not None and self.rssi >= self.conf[CONF_MIN_RSSI],
            wifi=self.wifi,
            inside=self.inside,
            position_at=self._position_at,
        )
        if self.machine.blocked and not self._blocked:
            self._note(
                "The phone's signal is heard, but its position is outside the "
                "zone, so this does not count as coming Home"
            )
        self._blocked = self.machine.blocked
        after = self.machine.state
        self._track_reception(now)
        if PRESENCE[before] != PRESENCE[after]:
            self.since = dt_util.utcnow().isoformat()
            self.reason = self.unreported = self._explain()
            self._came_home = now if PRESENCE[after] == "home" else None
        # A lost position does not start the time over.
        if self.inside is not None and self.inside != self._zone_inside:
            # As for Wi-Fi, the first answer is not a change.
            if self._zone_inside is not None:
                self._zone_since = dt_util.utcnow().isoformat()
                where = "inside" if self.inside else "outside"
                self._note(f"The phone reports a position {where} the zone")
            self._zone_inside = self.inside
        if self.wifi is not None and self.wifi != self._wifi_known:
            # The first answer is not a change: we do not know when it began.
            if self._wifi_known is not None:
                self._wifi_since = dt_util.utcnow().isoformat()
            self._wifi_known = self.wifi
        self._log_changes(now)
        if unlock:
            self.last_unlock = dt_util.utcnow().isoformat()
            self.hass.async_create_task(self._async_unlock(self.rssi))
        if before != after:
            self._log.info("State changed from %s to %s", before, after)
        self._update_transmitter(now)

        published = (after, self.machine.armed, self.last_unlock)
        if published != self._published:
            self._published = published
            self._store.async_delay_save(
                lambda: {
                    "state": self.machine.state,
                    "armed": self.machine.armed,
                    "last_unlock": self.last_unlock,
                    "since": self.since,
                    "reason": self.reason,
                },
                1,
            )

        values = self.diagnostics(now)
        live = tuple(values.pop(key) for key in LIVE)
        shown = (after, values)
        # Every update is a row in the database.
        if self._shown is None or shown != self._shown[0] or (
            live != self._shown[1] and now >= self._live_at
        ):
            self._shown = (shown, live)
            self._live_at = now + LIVE_INTERVAL
            async_dispatcher_send(self.hass, self.signal)

    def _explain(self) -> str:
        """The machine's reason, with what only Home Assistant knows."""
        reason = self.machine.reason or ""
        if self.rssi is not None and self.machine.state == HOME:
            return f"{reason} ({self.rssi} dBm)"
        if not self.machine.by_zone:
            return reason
        tracker = self.hass.states.get(self.conf.get(CONF_TRACKER, ""))
        zone = self.hass.states.get(self.conf.get(CONF_ZONE, ""))
        try:
            meters = distance(
                zone.attributes["latitude"],
                zone.attributes["longitude"],
                tracker.attributes["latitude"],
                tracker.attributes["longitude"],
            )
            radius = zone.attributes["radius"]
        except (AttributeError, KeyError):
            return reason
        accuracy = tracker.attributes.get("gps_accuracy", 0)
        return (
            f"{reason}. GPS: {meters:.0f} m from the zone centre, "
            f"accuracy {accuracy:.0f} m, radius {radius:.0f} m"
        )

    def _receiver(self) -> str | None:
        if self._heard is None:
            return None
        source = self._heard.source
        scanner = bluetooth.async_scanner_by_source(self.hass, source)
        return scanner.name if scanner else source

    def _describe(self, entity_id: str) -> tuple[str, str]:
        if (state := self.hass.states.get(entity_id)) is None:
            return entity_id, "not found"
        value = state.state
        if state.domain == "binary_sensor":
            value = {"on": "open", "off": "closed"}.get(value, value)
        return state.name, value

    def _zone_problem(self) -> str | None:
        """Why we cannot tell whether the phone is inside the zone."""
        tracker = self.conf.get(CONF_TRACKER)
        if not (tracker and self.conf.get(CONF_ZONE)):
            return "not_configured"
        return "no_position" if self.inside is None else None

    def _track_reception(self, now: float) -> None:
        """Timestamps the card can count from, so seconds need no state writes."""
        silent = self.machine.silent(now)
        if self.ble_present:
            self._silent_since = None
            if self._heard_since is None:
                self._heard_since = dt_util.utcnow().isoformat()
            return
        # Short gaps do not start the reception over.
        if silent >= self.conf[CONF_SILENCE]:
            self._heard_since = None
        heard = self.machine.last_heard
        if self._silent_since is None or self._silent_since[0] != heard:
            since = dt_util.utcnow() - timedelta(seconds=silent)
            self._silent_since = (heard, since.isoformat())

    def _timestamp(self, key: str, at: float | None, now: float) -> str | None:
        """A machine time as a timestamp, the same one for as long as it holds."""
        if at is None or at <= now:
            return None
        if key not in self._times or self._times[key][0] != at:
            when = dt_util.utcnow() + timedelta(seconds=at - now)
            self._times[key] = (at, when.isoformat())
        return self._times[key][1]

    def diagnostics(self, now: float) -> dict:
        """Everything the decision depends on, for the sensor's attributes."""
        wifi = self.conf.get(CONF_WIFI)
        doors = []
        for door in self._doors:
            name, state = self._describe(door)
            doors.append({"entity_id": door, "name": name, "state": state})
        lock = self.conf.get(CONF_LOCK)
        return {
            "person": self.name,
            "user_id": self.conf.get(CONF_USER),
            "detail": self.machine.state,
            "since": self.since,
            "reason": self.reason,
            "ble_heard": self.ble_present,
            "ble_signal": self.rssi,
            "ble_min_signal": self.conf[CONF_MIN_RSSI],
            "ble_heard_since": self._heard_since if self.ble_present else None,
            "ble_silent_since": (
                self._silent_since[1] if self._silent_since else None
            ),
            "ble_receiver": self._receiver() if self.ble_present else None,
            "bluetooth_receivers": bluetooth.async_scanner_count(
                self.hass, connectable=False
            ),
            "door_silence_seconds": self.conf[CONF_DOOR_SILENCE],
            "silence_seconds": self.conf[CONF_SILENCE],
            "wifi_silence_seconds": self.conf[CONF_WIFI_SILENCE],
            "away_after_seconds": self.conf[CONF_AWAY_AFTER],
            "leaving_until": (
                self._leaving_until if self.machine.state == LEAVING else None
            ),
            "unlock_on_return": self.machine.armed,
            "doors": doors,
            "lock_entity": lock,
            "lock_state": self._describe(lock)[1] if lock else None,
            "transmitter_entity": self._transmitter(now),
            "wifi_entity": wifi,
            "wifi_connected": self.wifi if wifi else None,
            "wifi_value": self._describe(wifi)[1] if wifi else None,
            "wifi_since": self._wifi_since if self.wifi is not None else None,
            "tracker_entity": self.conf.get(CONF_TRACKER),
            "inside_zone": self.inside,
            "zone_counts_at": self._timestamp(
                "zone", self.machine.zone_counts_at(), now
            ),
            "home_held_until": self._timestamp("home", self.machine.held_until, now),
            "zone_since": self._zone_since if self.inside is not None else None,
            "zone_problem": self._zone_problem(),
            "last_door_opened": self.last_door,
            "last_unlock": self.last_unlock,
            "dry_run": self.conf[CONF_DRY_RUN],
            "phone_check": self.phone_check.snapshot(),
        }

    def _log_changes(self, now: float) -> None:
        if not self._log.isEnabledFor(logging.DEBUG):
            return
        values = {
            "state": self.machine.state,
            "phone heard": self.ble_present,
            "wifi": self.wifi,
            "inside zone": self.inside,
        }
        for name, value in values.items():
            if self._logged.get(name) != value:
                self._log.debug("%s: %s -> %s", name, self._logged.get(name), value)
        self._logged = values
        if self.ble_present and now >= self._next_signal_log:
            self._next_signal_log = now + 10
            self._log.debug("Signal %s dBm from %s", self.rssi, self._receiver())

    async def _async_unlock(self, rssi: int) -> None:
        if self.conf[CONF_DRY_RUN]:
            self._log.debug("Dry run, not unlocking (signal %s dBm)", rssi)
            what = "would unlock now" if self.conf[CONF_UNLOCK] else "phone is back"
            self._note(f"Dry run: {what}")
            await self._async_notify(f"Dry run: {what} (signal {rssi} dBm)")
            return
        self._log.debug("Phone is back (signal %s dBm)", rssi)
        # For your own automations. Not sent during dry run.
        self.hass.bus.async_fire(
            EVENT_UNLOCK,
            {
                "name": self.name,
                "user_id": self.conf.get(CONF_USER),
                "rssi": rssi,
            },
        )
        lock = self.conf.get(CONF_LOCK)
        if not (self.conf[CONF_UNLOCK] and lock):
            await self._async_notify("Phone is back")
            return
        self._log.debug("Unlocking %s", lock)
        name, state = self._describe(lock)
        self._stop_waiting_for_lock()
        if state == "unlocked":
            self._note(f"Sent unlock to {name}, which already reported unlocked")
            waiting = False
        else:
            waiting = True
            self._note(f"Sent unlock to {name}")
            self._unlock_sent = time.monotonic()
            self._unlock_timeout = async_call_later(
                self.hass, LOCK_WAIT, self._lock_silent
            )
        try:
            await self.hass.services.async_call(
                "lock", "unlock", {"entity_id": lock}, blocking=True
            )
        except Exception:  # the user must hear about any failure
            self._log.exception("Unlocking failed")
            self._stop_waiting_for_lock()
            self._note(f"The unlock of {name} failed")
            await self._async_notify("Could not unlock the door")
        else:
            # Otherwise the message waits for the lock to say so.
            if not waiting:
                await self._async_notify("Door unlocked")

    def _note(self, message: str) -> None:
        """A line for Home Assistant's activity log."""
        self._log.debug(message)
        self.hass.bus.async_fire(
            EVENT_NOTE,
            {"name": self.name, "entity_id": self.entity_id, "message": message},
        )

    def _stop_waiting_for_lock(self) -> None:
        if self._unlock_timeout:
            self._unlock_timeout()
        self._unlock_timeout = self._unlock_sent = None
        self._opened_first = False

    @callback
    def _lock_changed(self, event: Event) -> None:
        new = event.data["new_state"]
        if self._unlock_sent is None or new is None or new.state not in (
            "unlocked",
            "open",
        ):
            return
        waited = time.monotonic() - self._unlock_sent
        opened_first = self._opened_first
        self._stop_waiting_for_lock()
        self._note(f"{new.name} reports unlocked {waited:.0f} s after the unlock was sent")
        if not opened_first:
            self.hass.async_create_task(self._async_notify("Door unlocked"))

    async def _lock_silent(self, _now) -> None:
        opened_first = self._opened_first
        self._stop_waiting_for_lock()
        name = self._describe(self.conf[CONF_LOCK])[0]
        self._note(f"{name} has not reported unlocked {LOCK_WAIT} s after the unlock was sent")
        if not opened_first:
            await self._async_notify("The lock has not confirmed that it unlocked")

    @callback
    def _transmitter_changed(self, event: Event) -> None:
        new = event.data["new_state"]
        if self._transmitter_asked is None or new is None:
            return
        wanted, asked = self._transmitter_asked
        if new.state != wanted:
            return
        self._transmitter_asked = None
        self._transmitter_tries = 0
        self._note(
            f"The phone reports the transmitter {wanted} "
            f"{time.monotonic() - asked:.0f} s after it was asked"
        )

    def _update_transmitter(self, now: float) -> None:
        """Off while the zone says you are away, on again at the first sign."""
        if not self.conf[CONF_TRANSMITTER]:
            return
        # The zone's answer is used at once here: waiting for it to settle
        # would only bring the signal back later.
        on = bool(
            self.machine.state != AWAY
            or not self.machine.by_zone
            or self.inside
            or self.wifi
        )
        if on != self._transmitter_on:
            self._transmitter_on = on
            self._transmitter_asked = ("Transmitting" if on else "Stopped", now)
            self._transmitter_tries = 1 if on else 0
            self._note(
                f"Asked the phone to turn the transmitter {'on' if on else 'off'}"
            )
        elif self._transmitter_tries and self.ble_present:
            self._transmitter_tries = 0
            return
        elif self._transmitter_tries and now >= self._transmitter_retry_at:
            self._transmitter_tries += 1
        else:
            return
        self._transmitter_retry_at = now + TRANSMITTER_RETRY
        last = self._transmitter_tries >= TRANSMITTER_TRIES
        if last:
            self._transmitter_tries = 0
        # The last one may wait for a phone that cannot be reached now.
        self._ask_transmitter(on, now_or_never=on and not last)

    def _ask_transmitter(self, on: bool, now_or_never: bool = False) -> None:
        if not self.conf[CONF_TRANSMITTER]:
            return
        # High priority also reaches a sleeping phone.
        data = {"command": "turn_on" if on else "turn_off", "priority": "high"}
        if now_or_never:
            data["ttl"] = 0
        self.hass.async_create_task(
            self._async_notify("command_ble_transmitter", data)
        )

    async def _async_notify(self, message: str, data: dict | None = None) -> None:
        if not (service := self.conf.get(CONF_NOTIFY)):
            return
        payload: dict = {"message": message}
        if data:
            payload["data"] = data
        try:
            await self.hass.services.async_call(
                "notify", service.removeprefix("notify."), payload, blocking=True
            )
        except Exception:
            self._log.exception("Notification through %s failed", service)
