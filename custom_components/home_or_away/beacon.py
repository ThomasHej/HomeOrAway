"""Recognising the phone's iBeacon advertisement."""

from __future__ import annotations

from uuid import UUID

from homeassistant.components import bluetooth
from homeassistant.core import HomeAssistant

APPLE_ID = 0x004C


def is_beacon(info: bluetooth.BluetoothServiceInfoBleak, uuid: bytes) -> bool:
    data = info.manufacturer_data.get(APPLE_ID)
    return bool(data) and data[:2] == b"\x02\x15" and data[2:18] == uuid


def last_heard(
    hass: HomeAssistant, uuid: str
) -> bluetooth.BluetoothServiceInfoBleak | None:
    """Return the newest advertisement from the phone, if any is remembered."""
    wanted = UUID(uuid).bytes
    return max(
        (
            info
            for info in bluetooth.async_discovered_service_info(
                hass, connectable=False
            )
            if is_beacon(info, wanted)
        ),
        key=lambda info: info.time,
        default=None,
    )
