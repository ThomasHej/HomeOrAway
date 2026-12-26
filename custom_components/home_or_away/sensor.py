"""The state sensor."""

from __future__ import annotations

import time

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import HomeOrAwayEntry
from .controller import SIGNAL_UPDATE, Controller
from .machine import AWAY, AWAY_NEARBY, HOME, LEAVING, STATES

# Leaving still counts as home: the phone has not disappeared yet.
PRESENCE = {HOME: "home", LEAVING: "home", AWAY_NEARBY: "nearby", AWAY: "away"}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HomeOrAwayEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities(
        [
            StateSensor(entry.runtime_data, entry.entry_id),
            PresenceSensor(entry.runtime_data, entry.entry_id),
        ]
    )


class StateSensor(SensorEntity):
    _attr_has_entity_name = True
    _attr_name = None
    _attr_should_poll = False
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = STATES
    _attr_translation_key = "state"
    # Live values that would only fill the database.
    _unrecorded_attributes = frozenset(
        {"ble_signal", "ble_silent_seconds", "leaving_seconds_left", "doors"}
    )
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
        return self._controller.diagnostics(time.monotonic())

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(self.hass, SIGNAL_UPDATE, self._update)
        )

    @callback
    def _update(self) -> None:
        self.async_write_ha_state()


class PresenceSensor(StateSensor):
    """Home, Nearby or Away, for use in automations."""

    _attr_name = "Presence"
    _attr_options = ["home", "nearby", "away"]
    _attr_translation_key = "presence"

    def __init__(self, controller: Controller, entry_id: str) -> None:
        super().__init__(controller, entry_id)
        self._attr_unique_id = f"{entry_id}_presence"
        self.entity_id = "sensor.home_or_away_presence"

    @property
    def native_value(self) -> str:
        return PRESENCE[self._controller.machine.state]

    @property
    def extra_state_attributes(self) -> dict:
        return {"arrived_by": self._controller.machine.arrived_by}
