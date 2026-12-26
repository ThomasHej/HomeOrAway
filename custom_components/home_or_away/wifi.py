"""Wi-Fi names the phone has been connected to, for the setup form."""

from __future__ import annotations

from datetime import timedelta

from homeassistant.core import HomeAssistant, State
from homeassistant.util import dt as dt_util

# What the Companion app and HA report when there is no network name.
NOT_NAMES = {"", "unknown", "unavailable", "<not connected>", "<unknown ssid>"}


async def recent_networks(hass: HomeAssistant, chosen: str | None) -> list[str]:
    """Return recent values of the phone Wi-Fi sensors, newest first."""
    entity_ids = [
        state.entity_id
        for state in hass.states.async_all("sensor")
        if state.entity_id.endswith(("_wi_fi_connection", "_wifi_connection"))
    ]
    if chosen and chosen.startswith("sensor.") and chosen not in entity_ids:
        entity_ids.append(chosen)
    if not entity_ids:
        return []

    states: list[State] = [s for e in entity_ids if (s := hass.states.get(e))]
    if "recorder" in hass.config.components:
        from homeassistant.components.recorder import get_instance, history

        def _read() -> list[State]:
            found = history.get_significant_states(
                hass,
                dt_util.utcnow() - timedelta(days=10),
                None,
                entity_ids,
                significant_changes_only=False,
                no_attributes=True,
            )
            return [state for values in found.values() for state in values]

        states += await get_instance(hass).async_add_executor_job(_read)

    newest = sorted(states, key=lambda state: state.last_changed, reverse=True)
    names = dict.fromkeys(s.state for s in newest if s.state.lower() not in NOT_NAMES)
    return list(names)[:10]
