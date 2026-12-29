import importlib.util
from pathlib import Path
import sys
import unittest

spec = importlib.util.spec_from_file_location(
    "machine",
    Path(__file__).parents[1] / "custom_components/home_or_away/machine.py",
)
m = importlib.util.module_from_spec(spec)
sys.modules["machine"] = m
spec.loader.exec_module(m)


class Phone:
    """Drives the machine one second at a time."""

    def __init__(self, wifi=None, inside=None):
        self.machine = m.Machine(m.Timing())
        self.now = 0
        self.heard_at = None
        self.ble = True
        self.strong = True
        self.wifi = wifi
        self.inside = inside
        self.unlocks = 0
        # Whether the phone keeps reporting its position.
        self.reporting = True
        self.position_at = None

    def run(self, seconds):
        for _ in range(seconds):
            self.now += 1
            if self.ble:
                self.heard_at = self.now
            if self.reporting:
                self.position_at = self.now
            self.unlocks += self.machine.update(
                self.now,
                heard_at=self.heard_at,
                strong=self.strong,
                wifi=self.wifi,
                inside=self.inside,
                position_at=self.position_at,
            )
        return self.machine.state

    def door(self):
        self.machine.door_opened(self.now)

    def walk_out(self, seconds, **changes):
        self.run(5)
        self.door()
        self.run(3)
        self.ble = False
        vars(self).update(changes)
        return self.run(seconds)

    def come_back(self):
        self.ble = True
        return self.run(1)


class MachineTest(unittest.TestCase):
    def test_fast_leave_after_door_ignores_wifi(self):
        phone = Phone(wifi=True)
        self.assertEqual(phone.walk_out(9), m.LEAVING)
        self.assertEqual(phone.run(1), m.AWAY_NEARBY)

    def test_return_unlocks_once(self):
        phone = Phone()
        phone.walk_out(60)
        self.assertEqual(phone.come_back(), m.HOME)
        self.assertEqual(phone.machine.arrived_by, "bluetooth")
        phone.run(5)
        self.assertEqual(phone.unlocks, 1)

    def test_short_dropout_at_the_door_does_not_unlock(self):
        phone = Phone()
        self.assertEqual(phone.walk_out(15), m.AWAY_NEARBY)
        self.assertEqual(phone.come_back(), m.HOME)
        self.assertEqual(phone.machine.arrived_by, "dropout")
        self.assertEqual(phone.unlocks, 0)

    def test_door_watch_ends(self):
        phone = Phone()
        phone.run(5)
        phone.door()
        self.assertEqual(phone.run(59), m.LEAVING)
        self.assertEqual(phone.run(1), m.HOME)
        phone.ble = False
        self.assertEqual(phone.run(119), m.HOME)
        self.assertEqual(phone.run(1), m.AWAY_NEARBY)

    def test_slow_leave_without_door_does_not_unlock(self):
        phone = Phone(wifi=True)
        phone.run(5)
        phone.ble = False
        self.assertEqual(phone.run(120), m.AWAY_NEARBY)
        phone.come_back()
        self.assertEqual(phone.unlocks, 0)

    def test_slow_leave_shortly_after_door_unlocks(self):
        phone = Phone()
        phone.run(5)
        phone.door()
        phone.run(200)
        phone.ble = False
        phone.run(120)
        phone.come_back()
        self.assertEqual(phone.unlocks, 1)

    def test_wifi_drop_shortens_the_wait(self):
        phone = Phone(wifi=True)
        phone.run(5)
        phone.ble = False
        phone.wifi = False
        self.assertEqual(phone.run(29), m.HOME)
        self.assertEqual(phone.run(1), m.AWAY_NEARBY)

    def test_wifi_that_was_never_connected_is_not_a_drop(self):
        phone = Phone(wifi=False)
        phone.run(5)
        phone.ble = False
        self.assertEqual(phone.run(60), m.HOME)

    def test_outside_zone_needs_silence(self):
        phone = Phone(inside=False)
        self.assertEqual(phone.run(60), m.HOME)
        phone.ble = False
        self.assertEqual(phone.run(30), m.AWAY)
        phone.inside = True
        phone.come_back()
        self.assertEqual(phone.unlocks, 1)

    def test_an_old_position_does_not_make_you_away(self):
        phone = Phone(wifi=True, inside=False)
        phone.run(5)
        # The phone never reported coming back into the zone.
        phone.reporting = False
        phone.run(600)
        phone.ble = phone.wifi = False
        self.assertEqual(phone.run(35), m.AWAY_NEARBY)
        phone.come_back()
        self.assertEqual(phone.unlocks, 0)

    def test_a_signal_at_the_door_while_the_phone_is_elsewhere(self):
        phone = Phone(inside=True)
        phone.walk_out(60, inside=False)
        self.assertEqual(phone.run(60), m.AWAY)
        self.assertEqual(phone.come_back(), m.AWAY)
        self.assertTrue(phone.machine.blocked)
        phone.reporting = False
        self.assertEqual(phone.run(118), m.AWAY)
        self.assertEqual(phone.unlocks, 0)
        # Without news the position no longer counts.
        self.assertEqual(phone.run(2), m.HOME)
        self.assertEqual(phone.unlocks, 1)

    def test_zone_and_wifi_bring_you_nearby_not_home(self):
        phone = Phone(inside=True)
        phone.walk_out(60)
        phone.inside = False
        self.assertEqual(phone.run(60), m.AWAY_NEARBY)
        self.assertEqual(phone.run(1), m.AWAY)
        phone.inside = True
        self.assertEqual(phone.run(60), m.AWAY)
        self.assertEqual(phone.run(1), m.AWAY_NEARBY)
        phone.wifi = True
        self.assertEqual(phone.run(900), m.AWAY_NEARBY)
        self.assertEqual(phone.unlocks, 0)

    def test_a_jumping_position_changes_nothing(self):
        phone = Phone(inside=True)
        phone.walk_out(60)
        for inside, seconds in ((False, 31), (True, 23), (False, 59)):
            phone.inside = inside
            self.assertEqual(phone.run(seconds), m.AWAY_NEARBY)
        self.assertEqual(phone.run(2), m.AWAY)

    def test_home_is_held_after_coming_back(self):
        phone = Phone()
        phone.walk_out(60)
        phone.come_back()
        # In for an umbrella and straight out again.
        phone.door()
        phone.run(3)
        phone.ble = False
        self.assertEqual(phone.run(56), m.LEAVING)
        self.assertEqual(phone.run(1), m.AWAY_NEARBY)
        self.assertEqual(phone.come_back(), m.HOME)
        self.assertEqual(phone.unlocks, 2)

    def test_away_by_time_when_location_is_unknown(self):
        phone = Phone()
        phone.run(5)
        phone.ble = False
        self.assertEqual(phone.run(599), m.AWAY_NEARBY)
        self.assertEqual(phone.run(1), m.AWAY)
        # No door and no zone: not proof of leaving, so no unlock.
        self.assertEqual(phone.come_back(), m.HOME)
        self.assertEqual(phone.unlocks, 0)

    def test_inside_zone_or_on_wifi_stays_nearby(self):
        for phone in (Phone(inside=True), Phone(wifi=True)):
            phone.run(5)
            phone.ble = False
            self.assertEqual(phone.run(3600), m.AWAY_NEARBY)

    def test_weak_signal_is_not_home(self):
        phone = Phone()
        phone.walk_out(60)
        phone.strong = False
        self.assertEqual(phone.come_back(), m.AWAY_NEARBY)
        phone.strong = True
        self.assertEqual(phone.run(1), m.HOME)
        self.assertEqual(phone.unlocks, 1)

    def test_restart_does_not_unlock_without_hearing_the_phone(self):
        machine = m.Machine(m.Timing(), m.AWAY_NEARBY, now=1000, armed=True)
        args = {"strong": True, "wifi": None, "inside": None}
        self.assertFalse(machine.update(1001, heard_at=None, **args))
        self.assertTrue(machine.update(1002, heard_at=1002, **args))




class ReasonTest(unittest.TestCase):
    def test_leaving_by_the_door_says_why(self):
        machine = m.Machine(m.Timing())
        machine.update(0, heard_at=0, strong=True, wifi=True, inside=True)
        machine.door_opened(1)
        machine.update(16, heard_at=5, strong=False, wifi=True, inside=True)
        self.assertEqual(
            machine.reason,
            "Door opened, then no Bluetooth for 11 s (10 s is enough). "
            "Last heard 4 s after the door",
        )
        machine.update(
            60, heard_at=5, strong=False, wifi=False, inside=False, position_at=60
        )
        self.assertEqual(machine.state, m.AWAY_NEARBY)
        machine.update(
            120, heard_at=5, strong=False, wifi=False, inside=False, position_at=60
        )
        self.assertEqual(
            machine.reason,
            "Outside the zone, not on Wi-Fi and no Bluetooth for 115 s",
        )
        self.assertTrue(machine.by_zone)


if __name__ == "__main__":
    unittest.main()
