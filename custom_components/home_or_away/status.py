"""Report whether the chosen devices are active, shown before saving."""

from __future__ import annotations

import time
from typing import Any

from homeassistant.components import bluetooth
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .beacon import last_heard, transmitters
from .const import CONF_BEACON, CONF_DOOR, CONF_LOCK, CONF_TRACKER, CONF_WIFI

OK = "✅"
PROBLEM = "⚠️"


def _ago(seconds: float) -> str:
    if seconds < 120:
        return f"{int(seconds)} s ago"
    if seconds < 7200:
        return f"{int(seconds // 60)} min ago"
    return f"{int(seconds // 3600)} h ago"


def _entity(hass: HomeAssistant, entity_id: str) -> str:
    if (state := hass.states.get(entity_id)) is None:
        return f"{PROBLEM} {entity_id}: not found"
    value = state.state
    if state.domain == "binary_sensor" and state.attributes.get("device_class") in (
        "door",
        "window",
        "opening",
        "garage_door",
    ):
        value = {"on": "open", "off": "closed"}.get(value, value)
    mark = PROBLEM if state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN) else OK
    age = (dt_util.utcnow() - state.last_reported).total_seconds()
    return f"{mark} {state.name}: {value} (reported {_ago(age)})"


def report(hass: HomeAssistant, conf: dict[str, Any]) -> str:
    """Return a Markdown list with one line per device."""
    entities = [*conf[CONF_DOOR], conf[CONF_LOCK]]
    entities += [e for key in (CONF_TRACKER, CONF_WIFI) if (e := conf.get(key))]
    lines = [_entity(hass, entity_id) for entity_id in entities]

    count = bluetooth.async_scanner_count(hass, connectable=False)
    lines.append(f"{OK if count else PROBLEM} Bluetooth receivers: {count}")

    if phone := transmitters(hass).get(conf[CONF_BEACON].lower()):
        mode = phone.attributes.get("Advertise mode")
        ok = phone.state == "Transmitting" and mode == "lowLatency"
        hint = "" if mode == "lowLatency" else ", set it to low latency"
        lines.append(
            f"{OK if ok else PROBLEM} {phone.name}: {phone.state}"
            f" (advertise mode {mode}{hint})"
        )

    if info := last_heard(hass, conf[CONF_BEACON]):
        age = time.monotonic() - info.time
        mark = OK if age < 60 else PROBLEM
        lines.append(
            f"{mark} Phone beacon: heard {_ago(age)}, signal {info.rssi} dBm"
        )
    else:
        lines.append(f"{PROBLEM} Phone beacon: not heard")
    return "\n".join(f"- {line}" for line in lines)
