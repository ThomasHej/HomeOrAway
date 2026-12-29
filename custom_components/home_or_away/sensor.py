"""The presence sensor. Its attributes feed the diagnostics card."""

from __future__ import annotations

import time

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.core import Context, HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import slugify

from . import HomeOrAwayEntry
from .const import EVENT_CHANGED
from .controller import Controller
from .machine import PRESENCE


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HomeOrAwayEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    for subentry_id, controller in entry.runtime_data.items():
        async_add_entities(
            [PresenceSensor(controller, subentry_id)],
            config_subentry_id=subentry_id,
        )


class PresenceSensor(SensorEntity):
    """Home, Nearby or Away, for use in automations."""

    _attr_has_entity_name = False
    _attr_should_poll = False
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = ["home", "nearby", "away"]
    _attr_translation_key = "presence"
    _attr_icon = "mdi:home-account"
    # Live values that would only fill the database.
    _unrecorded_attributes = frozenset(
        {
            "ble_signal",
            "ble_heard",
            "ble_heard_since",
            "ble_silent_since",
            "ble_receiver",
            "bluetooth_receivers",
            "leaving_until",
            "doors",
            "phone_check",
        }
    )

    def __init__(self, controller: Controller, entry_id: str) -> None:
        self._controller = controller
        self._attr_unique_id = f"{entry_id}_presence"
        self.entity_id = f"sensor.{slugify(controller.name)}_presence"
        # The name keeps it apart from the person entity.
        self._attr_name = f"{controller.name} presence"

    @property
    def native_value(self) -> str:
        return PRESENCE[self._controller.machine.state]

    @property
    def extra_state_attributes(self) -> dict:
        return {
            "arrived_by": self._controller.machine.arrived_by,
            **self._controller.diagnostics(time.monotonic()),
        }

    async def async_added_to_hass(self) -> None:
        self._controller.entity_id = self.entity_id
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, self._controller.signal, self._update
            )
        )

    @callback
    def _update(self) -> None:
        if reason := self._controller.unreported:
            self._controller.unreported = None
            # Makes the logbook show the reason as the cause of this change.
            context = Context()
            self.hass.bus.async_fire(
                EVENT_CHANGED,
                {
                    "name": self._attr_name,
                    "entity_id": self.entity_id,
                    "presence": self.native_value,
                    "reason": reason,
                },
                context=context,
            )
            self.async_set_context(context)
        self.async_write_ha_state()
