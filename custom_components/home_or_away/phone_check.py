"""A test from the card: ask the phone for its sensors and log what arrives.

It runs here rather than in the browser, which a phone pauses when you walk
out. It only observes and never changes presence or unlocks by itself.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta

from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_state_report_event,
    async_track_time_interval,
)
from homeassistant.util import dt as dt_util

# The push service limits how many messages a phone gets per day.
MAX_CALLS = 20
MAX_UPDATES = 30


class PhoneCheck:
    def __init__(
        self, hass: HomeAssistant, service: str | None, phone: list[str], signal: str
    ) -> None:
        self.hass = hass
        self.service = service.removeprefix("notify.") if service else None
        # Entities of the phone that the setup knows about.
        self._phone = phone
        self._signal = signal
        self.running = False
        self.interval = 30
        self.calls: list[dict] = []
        self._unsubs: list[Callable] = []

    def add(self, entity_id: str) -> None:
        """Another entity of the phone, found after we started."""
        self._phone.append(entity_id)

    def snapshot(self) -> dict:
        """A copy, so that Home Assistant sees when it has changed."""
        return {
            "available": self.service is not None,
            "running": self.running,
            "interval": self.interval,
            "max_calls": MAX_CALLS,
            "calls": [{**c, "updates": list(c["updates"])} for c in self.calls],
        }

    def _entities(self) -> list[str]:
        """Every entity on the same device as the phone's configured ones."""
        registry = er.async_get(self.hass)
        found = set(self._phone)
        for entity_id in self._phone:
            entry = registry.async_get(entity_id)
            if entry and entry.device_id:
                found.update(
                    e.entity_id
                    for e in er.async_entries_for_device(registry, entry.device_id)
                )
        return sorted(found)

    async def async_start(self, interval: int) -> None:
        self.stop()
        if self.service is None:
            return
        self.running = True
        self.interval = interval
        self.calls = []
        entities = self._entities()
        self._unsubs = [
            # Changed values, and values sent again unchanged.
            async_track_state_change_event(self.hass, entities, self._received),
            async_track_state_report_event(self.hass, entities, self._received),
            async_track_time_interval(
                self.hass, self._tick, timedelta(seconds=interval)
            ),
        ]
        await self._ask()

    @callback
    def stop(self) -> None:
        while self._unsubs:
            self._unsubs.pop()()
        if self.running:
            self.running = False
            self._changed()

    async def _tick(self, _now) -> None:
        # The last call also gets a whole pause to be answered in.
        if len(self.calls) >= MAX_CALLS:
            self.stop()
        else:
            await self._ask()

    async def _ask(self) -> None:
        call = {"sent": dt_util.utcnow().isoformat(), "error": None, "updates": []}
        self.calls.append(call)
        self._changed()
        try:
            await self.hass.services.async_call(
                "notify",
                self.service,
                {
                    "message": "command_update_sensors",
                    "data": {"ttl": 0, "priority": "high"},
                },
                blocking=True,
            )
        except Exception as error:  # shown in the log on the card
            call["error"] = str(error)
            self._changed()

    @callback
    def _received(self, event: Event) -> None:
        state = event.data.get("new_state")
        if state is None or not self.calls:
            return
        updates = self.calls[-1]["updates"]
        if len(updates) >= MAX_UPDATES:
            return
        value = state.state
        if (accuracy := state.attributes.get("gps_accuracy")) is not None:
            value = f"{value} (GPS accuracy {accuracy:.0f} m)"
        updates.append(
            {
                "at": dt_util.utcnow().isoformat(),
                "name": state.name,
                "value": value,
                # Reported events carry no old state.
                "changed": "old_state" in event.data,
            }
        )
        self._changed()

    @callback
    def _changed(self) -> None:
        async_dispatcher_send(self.hass, self._signal)
