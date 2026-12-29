"""Explains presence changes in Home Assistant's activity log."""

from __future__ import annotations

from collections.abc import Callable

from homeassistant.components.logbook import (
    LOGBOOK_ENTRY_ENTITY_ID,
    LOGBOOK_ENTRY_MESSAGE,
    LOGBOOK_ENTRY_NAME,
)
from homeassistant.core import Event, HomeAssistant, callback

from .const import DOMAIN, EVENT_CHANGED, EVENT_NOTE


@callback
def async_describe_events(
    hass: HomeAssistant, async_describe_event: Callable
) -> None:
    @callback
    def describe(event: Event) -> dict[str, str]:
        return {
            LOGBOOK_ENTRY_NAME: event.data["name"],
            LOGBOOK_ENTRY_MESSAGE: (
                f"changed to {event.data['presence']}: {event.data['reason']}"
            ),
            LOGBOOK_ENTRY_ENTITY_ID: event.data["entity_id"],
        }

    @callback
    def describe_note(event: Event) -> dict[str, str]:
        entry = {
            LOGBOOK_ENTRY_NAME: f"{event.data['name']} presence",
            LOGBOOK_ENTRY_MESSAGE: event.data["message"],
        }
        if entity_id := event.data["entity_id"]:
            entry[LOGBOOK_ENTRY_ENTITY_ID] = entity_id
        return entry

    async_describe_event(DOMAIN, EVENT_CHANGED, describe)
    async_describe_event(DOMAIN, EVENT_NOTE, describe_note)
