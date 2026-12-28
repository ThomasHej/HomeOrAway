"""Times HA's entities forget at a restart, read from the recorder's history.

Only for display: unlocking never depends on these.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta

from homeassistant.core import HomeAssistant, State
from homeassistant.util import dt as dt_util


async def _history(hass: HomeAssistant, entity_id: str) -> list[State]:
    """Return the entity's recorded state changes, oldest first."""
    if "recorder" not in hass.config.components:
        return []
    from homeassistant.components.recorder import get_instance, history

    recorder = get_instance(hass)
    start = dt_util.utcnow() - timedelta(days=recorder.keep_days)

    def _read() -> list[State]:
        # Attribute changes too: a tracker moves without changing state.
        found = history.get_significant_states(
            hass, start, None, [entity_id], significant_changes_only=False
        )
        return found.get(entity_id.lower(), [])

    return await recorder.async_add_executor_job(_read)


async def last_opened(hass: HomeAssistant, doors: list[str]) -> datetime | None:
    """When any of the doors last went from closed to open."""
    times = []
    for door in doors:
        states = await _history(hass, door)
        times += [
            new.last_updated
            for old, new in zip(states, states[1:])
            if (old.state, new.state) == ("off", "on")
        ]
    return max(times, default=None)


async def unchanged_since(
    hass: HomeAssistant, entity_id: str, meaning: Callable[[State], bool | None]
) -> tuple[bool | None, datetime | None]:
    """What the entity's latest state means, and since when it has meant that.

    States that mean None are skipped. The time is None when the history
    does not reach back to a different meaning.
    """
    values = [
        (value, state.last_updated)
        for state in await _history(hass, entity_id)
        if (value := meaning(state)) is not None
    ]
    if not values:
        return None, None
    current, since = values[-1]
    for value, changed in reversed(values):
        if value != current:
            return current, since
        since = changed
    return current, None
