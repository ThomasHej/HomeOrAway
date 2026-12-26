import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location(
    "machine",
    Path(__file__).parents[1] / "custom_components/home_or_away/machine.py",
)
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


def step(machine, now, ble=False, near=None, wifi=False, inside=True):
    return machine.update(
        now,
        ble_present=ble,
        ble_near=ble if near is None else near,
        wifi=wifi,
        inside=inside,
    )


class MachineTest(unittest.TestCase):
    def away(self):
        machine = m.Machine(180)
        machine.door_opened(0, ble_present=True)
        step(machine, 60)
        self.assertEqual(machine.state, m.AWAY_NEARBY)
        return machine

    def test_full_trip(self):
        machine = self.away()
        self.assertFalse(step(machine, 100, inside=False))
        self.assertEqual(machine.state, m.AWAY)
        self.assertFalse(step(machine, 200, inside=True))
        self.assertEqual(machine.state, m.AWAY_NEARBY)
        self.assertTrue(step(machine, 300, ble=True))
        self.assertEqual(machine.state, m.LEAVING)
        self.assertFalse(step(machine, 480, ble=True))
        self.assertEqual(machine.state, m.HOME)

    def test_unlocks_only_once(self):
        machine = self.away()
        self.assertTrue(step(machine, 100, ble=True))
        self.assertFalse(step(machine, 101, ble=True))

    def test_heard_too_early_then_lost_unlocks_again(self):
        machine = self.away()
        self.assertTrue(step(machine, 100, ble=True))
        step(machine, 170)
        self.assertEqual(machine.state, m.AWAY_NEARBY)
        self.assertTrue(step(machine, 200, ble=True))

    def test_sleeping_phone_without_door_does_nothing(self):
        machine = m.Machine(180)
        step(machine, 100)
        self.assertEqual(machine.state, m.HOME)
        self.assertFalse(step(machine, 200, ble=True))

    def test_phone_already_silent_when_door_opens(self):
        machine = m.Machine(180)
        machine.door_opened(0, ble_present=False)
        self.assertEqual(machine.state, m.HOME)

    def test_wifi_keeps_leaving_until_lost(self):
        machine = m.Machine(180)
        machine.door_opened(0, ble_present=True)
        step(machine, 60, wifi=True)
        self.assertEqual(machine.state, m.LEAVING)
        step(machine, 180, wifi=True)
        self.assertEqual(machine.state, m.HOME)

    def test_missed_geofence_event_still_unlocks(self):
        machine = self.away()
        step(machine, 100, inside=False)
        self.assertTrue(step(machine, 200, ble=True, inside=False))

    def test_weak_signal_and_wifi_do_not_unlock(self):
        machine = self.away()
        self.assertFalse(step(machine, 100, ble=True, near=False, wifi=True))
        self.assertEqual(machine.state, m.AWAY_NEARBY)

    def test_long_wifi_means_home(self):
        machine = self.away()
        step(machine, 100, wifi=True)
        step(machine, 100 + m.WIFI_HOME_AFTER, wifi=True)
        self.assertEqual(machine.state, m.HOME)
        self.assertEqual(machine.arrived_by, "wifi")

    def test_unknown_location_changes_nothing(self):
        machine = self.away()
        step(machine, 100, inside=None)
        self.assertEqual(machine.state, m.AWAY_NEARBY)

    def test_restored_leaving_state_times_out(self):
        machine = m.Machine(180, m.LEAVING, now=1000)
        step(machine, 1180, ble=True)
        self.assertEqual(machine.state, m.HOME)


if __name__ == "__main__":
    unittest.main()
