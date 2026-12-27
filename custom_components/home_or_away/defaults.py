"""Suggested answers for the setup form, worked out from the chosen phone."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .beacon import transmitters
from .const import (
    CONF_DOOR,
    CONF_LOCK,
    CONF_NAME,
    CONF_NOTIFY,
    CONF_SSID,
    CONF_TRACKER,
    CONF_WIFI,
    CONF_ZONE,
    DEFAULTS,
    DOMAIN,
)
from .wifi import NOT_NAMES, recent_networks

DOOR_CLASSES = ["door", "window", "opening", "garage_door"]


def _door_sensors(hass: HomeAssistant, lock: str | None) -> list[str]:
    """The lock's own door sensor, or the only door sensor there is."""
    doors = [
        state.entity_id
        for state in hass.states.async_all("binary_sensor")
        if state.attributes.get("device_class") in ("door", "opening", "garage_door")
    ]
    registry = er.async_get(hass)
    if lock and (entry := registry.async_get(lock)) and entry.device_id:
        own = [
            e.entity_id
            for e in er.async_entries_for_device(registry, entry.device_id)
            if e.entity_id in doors
        ]
        if own:
            return own
    return doors if len(doors) == 1 else []


async def suggestions(hass: HomeAssistant, uuid: str) -> dict[str, Any]:
    values: dict[str, Any] = dict(DEFAULTS)
    name = "Phone"
    if phone := transmitters(hass).get(uuid.lower()):
        # The Companion app names its entities after the phone.
        prefix = phone.entity_id.split(".")[1].removesuffix("_ble_transmitter")
        name = phone.name.removesuffix(" BLE transmitter")

        tracker = f"device_tracker.{prefix}"
        if hass.states.get(tracker):
            values[CONF_TRACKER] = tracker
            if hass.states.get("zone.home"):
                values[CONF_ZONE] = "zone.home"
            for person in hass.states.async_all("person"):
                if tracker in person.attributes.get("device_trackers", []):
                    name = person.name

        for suffix in ("wi_fi_connection", "wifi_connection"):
            wifi = f"sensor.{prefix}_{suffix}"
            if (state := hass.states.get(wifi)) is None:
                continue
            networks = await recent_networks(hass, wifi)
            if state.state.lower() not in NOT_NAMES:
                networks = [state.state, *networks]
            if networks:
                values[CONF_WIFI] = wifi
                values[CONF_SSID] = networks[0]

        if hass.services.has_service("notify", f"mobile_app_{prefix}"):
            values[CONF_NOTIFY] = f"mobile_app_{prefix}"
    values[CONF_NAME] = name

    # A second person most likely uses the same door.
    if entries := hass.config_entries.async_entries(DOMAIN):
        conf = entries[0].options or entries[0].data
        for key in (CONF_DOOR, CONF_LOCK):
            if conf.get(key):
                values[key] = conf[key]
    else:
        locks = hass.states.async_entity_ids("lock")
        if len(locks) == 1:
            values[CONF_LOCK] = locks[0]
        if doors := _door_sensors(hass, values.get(CONF_LOCK)):
            values[CONF_DOOR] = doors
    return values
