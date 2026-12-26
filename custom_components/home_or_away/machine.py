"""The Home/Away state machine. No Home Assistant imports, so it is easy to test."""

from __future__ import annotations

HOME = "home"
LEAVING = "leaving"
AWAY_NEARBY = "away_nearby"
AWAY = "away"

STATES = [HOME, LEAVING, AWAY_NEARBY, AWAY]

# Wi-Fi alone never unlocks. If it stays connected this long while we think
# you are away, you got in some other way.
WIFI_HOME_AFTER = 600


class Machine:
    """Times are seconds from any monotonic clock."""

    def __init__(self, window: float, state: str = HOME, now: float = 0) -> None:
        self.window = window
        self.state = state if state in STATES else HOME
        self._deadline = now + window if self.state == LEAVING else None
        self._wifi_since: float | None = None
        # How you last got home: "bluetooth" or "wifi".
        self.arrived_by: str | None = None

    def remaining(self, now: float) -> float | None:
        """Seconds left of the leaving window, or None when not leaving."""
        if self.state != LEAVING:
            return None
        return max(0.0, self._deadline - now)

    def door_opened(self, now: float, ble_present: bool) -> None:
        """Start watching for the phone to disappear.

        Only if it is being heard now: a phone that was already silent
        tells us nothing about leaving.
        """
        if self.state in (HOME, LEAVING) and ble_present:
            self._start_leaving(now)

    def update(
        self,
        now: float,
        *,
        ble_present: bool,
        ble_near: bool,
        wifi: bool,
        inside: bool | None,
    ) -> bool:
        """Advance on the current inputs. Return True when the door should unlock.

        inside is None when the phone's location is unknown.
        """
        if self.state == LEAVING:
            if not ble_present and not wifi:
                self.state = AWAY_NEARBY
                self._wifi_since = None
            elif now >= self._deadline:
                self.state = HOME
            return False

        if self.state == HOME:
            return False

        # Away states. Bluetooth is checked first and in both of them, so a
        # missed geofence event cannot lock you out.
        if ble_near:
            self._start_leaving(now)
            self.arrived_by = "bluetooth"
            return True

        if not wifi:
            self._wifi_since = None
        elif self._wifi_since is None:
            self._wifi_since = now
        elif now - self._wifi_since >= WIFI_HOME_AFTER:
            self.state = HOME
            self.arrived_by = "wifi"
            return False

        if self.state == AWAY_NEARBY and inside is False:
            self.state = AWAY
        elif self.state == AWAY and inside is True:
            self.state = AWAY_NEARBY
        return False

    def _start_leaving(self, now: float) -> None:
        self.state = LEAVING
        self._deadline = now + self.window
