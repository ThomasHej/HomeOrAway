"""Feeds Home Assistant inputs into the state machine and acts on the result."""

from __future__ import annotations

from datetime import timedelta
import logging
import time
from uuid import UUID

from homeassistant.components import bluetooth
from homeassistant.components.zone import in_zone
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_time_interval,
)
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import (
    CONF_BEACON,
    CONF_BLE_TIMEOUT,
    CONF_DOOR,
    CONF_DRY_RUN,
    CONF_LOCK,
    CONF_MIN_RSSI,
    CONF_NOTIFY,
    CONF_SSID,
    CONF_TRACKER,
    CONF_TRANSMITTER,
    CONF_WIFI,
    CONF_WINDOW,
    CONF_ZONE,
    DEFAULTS,
    DOMAIN,
)
from .machine import AWAY, HOME, Machine

_LOGGER = logging.getLogger(__name__)

APPLE_ID = 0x004C
SIGNAL_UPDATE = f"{DOMAIN}_update"


class Controller:
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        # The options form omits cleared optional fields, so it replaces the data.
        self.conf = {**DEFAULTS, **(entry.options or entry.data)}
        self._beacon = UUID(self.conf[CONF_BEACON]).bytes
        self._store: Store[dict] = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}")
        self._unsubs: list = []
        self.machine: Machine
        self.ble_present = False
        self.rssi: int | None = None
        self.wifi = False
        self.inside: bool | None = None
        self.last_unlock: str | None = None
        self._grace_until = 0.0
        self._published: tuple | None = None

    async def async_start(self) -> None:
        saved = await self._store.async_load() or {}
        now = time.monotonic()
        self.machine = Machine(self.conf[CONF_WINDOW], saved.get("state", HOME), now)
        self.last_unlock = saved.get("last_unlock")
        # Give the scanners time to report before treating the phone as gone.
        self._grace_until = now + self.conf[CONF_BLE_TIMEOUT]

        self._unsubs.append(
            async_track_state_change_event(
                self.hass, [self.conf[CONF_DOOR]], self._door_changed
            )
        )
        watched = [
            e for e in (self.conf.get(CONF_WIFI), self.conf[CONF_TRACKER]) if e
        ]
        self._unsubs.append(
            async_track_state_change_event(self.hass, watched, self._input_changed)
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
        if self.machine.state != AWAY:
            self._set_transmitter(True)

    @callback
    def async_stop(self) -> None:
        while self._unsubs:
            self._unsubs.pop()()
        # Never leave the phone silent with nothing left to wake it.
        self._set_transmitter(True)

    def _is_beacon(self, info: bluetooth.BluetoothServiceInfoBleak) -> bool:
        data = info.manufacturer_data.get(APPLE_ID)
        return bool(data) and data[:2] == b"\x02\x15" and data[2:18] == self._beacon

    def _read_ble(self, now: float) -> None:
        # HA does not call back for repeated identical advertisements, so
        # presence comes from the time each one was last heard.
        newest = None
        for info in bluetooth.async_discovered_service_info(
            self.hass, connectable=False
        ):
            if self._is_beacon(info) and (newest is None or info.time > newest.time):
                newest = info
        timeout = self.conf[CONF_BLE_TIMEOUT]
        self.ble_present = newest is not None and now - newest.time < timeout
        self.rssi = newest.rssi if self.ble_present else None

    def _read_wifi(self) -> bool:
        if not (entity_id := self.conf.get(CONF_WIFI)):
            return False
        if (state := self.hass.states.get(entity_id)) is None:
            return False
        if ssid := self.conf.get(CONF_SSID):
            return state.state == ssid
        return state.state in ("home", "on")

    def _read_inside(self) -> bool | None:
        tracker = self.hass.states.get(self.conf[CONF_TRACKER])
        zone = self.hass.states.get(self.conf[CONF_ZONE])
        if tracker is None or zone is None:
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
        self._read_ble(now)
        self.machine.door_opened(now, self.ble_present)
        self._evaluate()

    @callback
    def _input_changed(self, event: Event) -> None:
        self._evaluate()

    @callback
    def _advertisement(
        self,
        info: bluetooth.BluetoothServiceInfoBleak,
        change: bluetooth.BluetoothChange,
    ) -> None:
        if self._is_beacon(info):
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
            # During startup grace, silence does not count.
            ble_present=self.ble_present or now < self._grace_until,
            ble_near=self.ble_present and self.rssi >= self.conf[CONF_MIN_RSSI],
            wifi=self.wifi,
            inside=self.inside,
        )
        after = self.machine.state
        if unlock:
            self.last_unlock = dt_util.utcnow().isoformat()
            self.hass.async_create_task(self._async_unlock(self.rssi))
        if before != after:
            _LOGGER.info("State changed from %s to %s", before, after)
            if after == AWAY:
                self._set_transmitter(False)
            elif before == AWAY:
                self._set_transmitter(True)

        published = (after, self.ble_present, self.wifi, self.inside, self.last_unlock)
        if published != self._published:
            self._published = published
            self._store.async_delay_save(
                lambda: {
                    "state": self.machine.state,
                    "last_unlock": self.last_unlock,
                },
                1,
            )
            async_dispatcher_send(self.hass, SIGNAL_UPDATE)

    async def _async_unlock(self, rssi: int) -> None:
        if self.conf[CONF_DRY_RUN]:
            await self._async_notify(f"Dry run: would unlock now (signal {rssi} dBm)")
            return
        try:
            await self.hass.services.async_call(
                "lock",
                "unlock",
                {"entity_id": self.conf[CONF_LOCK]},
                blocking=True,
            )
        except Exception:  # the user must hear about any failure
            _LOGGER.exception("Unlocking failed")
            await self._async_notify("Could not unlock the door")
        else:
            await self._async_notify("Door unlocked")

    def _set_transmitter(self, on: bool) -> None:
        if not self.conf[CONF_TRANSMITTER]:
            return
        self.hass.async_create_task(
            self._async_notify(
                "command_ble_transmitter",
                {"command": "turn_on" if on else "turn_off"},
            )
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
            _LOGGER.exception("Notification through %s failed", service)
