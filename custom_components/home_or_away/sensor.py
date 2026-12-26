"""The state sensor."""

from __future__ import annotations

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import HomeOrAwayEntry
from .controller import SIGNAL_UPDATE, Controller
from .machine import STATES


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HomeOrAwayEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([StateSensor(entry.runtime_data, entry.entry_id)])


class StateSensor(SensorEntity):
    _attr_has_entity_name = True
    _attr_name = None
    _attr_should_poll = False
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = STATES
    _attr_translation_key = "state"
    _attr_icon = "mdi:home-account"

    def __init__(self, controller: Controller, entry_id: str) -> None:
        self._controller = controller
        self._attr_unique_id = entry_id
        self.entity_id = "sensor.home_or_away"

    @property
    def native_value(self) -> str:
        return self._controller.machine.state

    @property
    def extra_state_attributes(self) -> dict:
        c = self._controller
        return {
            "ble_heard": c.ble_present,
            "ble_signal": c.rssi,
            "wifi_connected": c.wifi,
            "inside_zone": c.inside,
            "last_unlock": c.last_unlock,
        }

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(self.hass, SIGNAL_UPDATE, self._update)
        )

    @callback
    def _update(self) -> None:
        self.async_write_ha_state()
