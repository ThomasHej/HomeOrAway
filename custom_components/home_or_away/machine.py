"""The Home/Away state machine. No Home Assistant imports, so it is easy to test."""

from __future__ import annotations

from dataclasses import dataclass

HOME = "home"
LEAVING = "leaving"
AWAY_NEARBY = "away_nearby"
AWAY = "away"

STATES = [HOME, LEAVING, AWAY_NEARBY, AWAY]
# Leaving still counts as home: the phone has not disappeared yet.
PRESENCE = {HOME: "home", LEAVING: "home", AWAY_NEARBY: "nearby", AWAY: "away"}


def span(seconds: float) -> str:
    """A duration for people."""
    return f"{seconds:.0f} s" if seconds < 120 else f"{seconds / 60:.0f} min"

# A door event can arrive a little after the phone has already gone quiet.
DOOR_DELAY = 30


@dataclass
class Timing:
    """All in seconds."""

    door_watch: float = 60
    door_silence: float = 10
    silence: float = 120
    wifi_silence: float = 30
    min_away: float = 30
    door_memory: float = 300
    # Only used when the phone's location is unknown.
    away_after: float = 600


class Machine:
    """Times are seconds from any monotonic clock."""

    def __init__(
        self,
        timing: Timing,
        state: str = HOME,
        now: float = 0,
        armed: bool = False,
    ) -> None:
        self.timing = timing
        self.state = state if state in STATES else HOME
        # A saved door watch cannot be resumed.
        if self.state == LEAVING:
            self.state = HOME
        # Whether coming back should unlock.
        self.armed = armed
        # How you last got home: "bluetooth", or "dropout" when it should not
        # count as an arrival.
        self.arrived_by: str | None = None
        # Why presence last changed, and whether the zone decided it.
        self.reason: str | None = None
        self.by_zone = False
        # Silence is counted from the start until the phone is first heard.
        self.last_heard = now
        self._left_at = now - timing.min_away
        self._door_at: float | None = None
        self._wifi: bool | None = None
        self._wifi_dropped: float | None = None

    def silent(self, now: float) -> float:
        return max(0.0, now - self.last_heard)

    def remaining(self, now: float) -> float | None:
        """Seconds left of the door watch, or None when not watching."""
        if self.state != LEAVING:
            return None
        return max(0.0, self._door_at + self.timing.door_watch - now)

    def door_opened(self, now: float) -> None:
        self._door_at = now
        if self.state == HOME and self.silent(now) < self.timing.silence:
            self.state = LEAVING

    def update(
        self,
        now: float,
        *,
        heard_at: float | None,
        strong: bool,
        wifi: bool | None,
        inside: bool | None,
    ) -> bool:
        """Advance on the current inputs. Return True when the door should unlock.

        heard_at is when the phone was last heard, strong whether that signal
        is good enough to count as home. wifi is None when not configured and
        inside is None when the phone's location is unknown.
        """
        t = self.timing
        if heard_at is not None:
            self.last_heard = max(self.last_heard, heard_at)
        heard = heard_at is not None and now - heard_at < t.door_silence
        silent = self.silent(now)

        if wifi:
            self._wifi_dropped = None
        elif wifi is False and self._wifi:
            self._wifi_dropped = now
        self._wifi = wifi
        outside = inside is False and not wifi and silent >= t.wifi_silence

        if self.state in (HOME, LEAVING):
            door = self._door_at
            fast = (
                self.state == LEAVING
                and silent >= t.door_silence
                and self.last_heard <= door + t.door_watch
            )
            dropped = (
                self._wifi_dropped is not None
                and self._wifi_dropped >= self.last_heard - t.silence
                and silent >= t.wifi_silence
            )
            if fast or dropped or outside or silent >= t.silence:
                self._left_at = self.last_heard
                self.armed = outside or (
                    door is not None
                    and -DOOR_DELAY <= self.last_heard - door <= t.door_memory
                )
                self.state = AWAY if outside else AWAY_NEARBY
                self.by_zone = outside
                lost = f"no Bluetooth for {span(silent)}"
                if outside:
                    self.reason = f"Outside the zone, not on Wi-Fi and {lost}"
                elif fast:
                    after = max(0.0, self.last_heard - door)
                    self.reason = (
                        f"Door opened, then {lost} ({span(t.door_silence)} is enough). "
                        f"Last heard {span(after)} after the door"
                    )
                elif dropped:
                    self.reason = f"Wi-Fi disconnected and {lost}"
                else:
                    self.reason = f"Heard nothing: {lost}"
            elif self.state == LEAVING and now >= door + t.door_watch:
                # A silence that began inside the watch may still complete.
                if heard or now >= door + t.door_watch + t.door_silence:
                    self.state = HOME
            return False

        if heard and strong:
            unlock = self.armed and now - self._left_at >= t.min_away
            self.state = HOME
            self.armed = False
            self.arrived_by = "bluetooth" if unlock else "dropout"
            self.reason = "Bluetooth heard again"
            self.by_zone = False
            return unlock

        if self.state == AWAY_NEARBY and outside:
            self.state = AWAY
            # Leaving the zone is a real departure, door event or not.
            self.armed = True
            self.by_zone = True
            self.reason = (
                f"Outside the zone, not on Wi-Fi and no Bluetooth for {span(silent)}"
            )
        elif (
            self.state == AWAY_NEARBY
            and inside is None
            and not wifi
            and silent >= t.away_after
        ):
            # Silence is not proof of leaving, so this does not arm the unlock.
            self.state = AWAY
            self.by_zone = False
            self.reason = (
                f"Position unknown, not on Wi-Fi and no Bluetooth for {span(silent)}"
            )
        elif self.state == AWAY and (inside or wifi):
            self.state = AWAY_NEARBY
            self.by_zone = bool(inside)
            self.reason = "Inside the zone again" if inside else "Connected to Wi-Fi again"
        return False
