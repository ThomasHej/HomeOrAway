"""Setup, run inside a real Home Assistant."""

import time
from types import SimpleNamespace

import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    MockUser,
    async_mock_service,
)
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)

from custom_components.home_or_away.past import last_opened, unchanged_since
from homeassistant.config_entries import SOURCE_USER
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component

DOMAIN = "home_or_away"
UUID_1 = "00000000-0000-0000-0000-000000000001"
UUID_2 = "00000000-0000-0000-0000-000000000002"

INPUT = {
    "name": "Anna",
    "door_sensor": ["binary_sensor.front"],
    "lock": "lock.front",
    "beacon_uuid": UUID_1,
    "leave": None,
    "door_watch": 60,
    "door_silence": 10,
    "silence": 120,
    "wifi_silence": 30,
    "min_away": 30,
    "door_memory": 300,
    "away_after": 600,
    "home_hold": 60,
    "zone_delay": 60,
    "min_rssi": -100,
    "dry_run": True,
    "control_transmitter": False,
    "unlock_when_home": True,
}
del INPUT["leave"]


@pytest.fixture(autouse=True)
def _setup(enable_custom_integrations, enable_bluetooth):
    """Load this integration with Bluetooth faked."""


@pytest.fixture
def anna(hass):
    return MockUser(name="Anna Jensen").add_to_hass(hass)


@pytest.fixture
def bo(hass):
    return MockUser(name="Bo Hansen").add_to_hass(hass)


def phone(hass, user, prefix, uuid):
    """A Companion app phone belonging to this user's person."""
    hass.states.async_set(
        f"sensor.{prefix}_ble_transmitter",
        "Transmitting",
        {
            "id": f"{uuid}_100_1",
            "friendly_name": f"{prefix} BLE transmitter",
            "Transmitting power": "high",
            "Advertise mode": "lowPower",
        },
    )
    hass.states.async_set(f"device_tracker.{prefix}", "home")
    hass.states.async_set(
        f"person.{prefix}",
        "home",
        {"user_id": user.id, "device_trackers": [f"device_tracker.{prefix}"]},
    )


async def add_integration(hass):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    await hass.async_block_till_done()
    return result["result"]


async def choose_user(hass, entry, user):
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "person"), context={"source": SOURCE_USER}
    )
    return await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"user_id": user.id}
    )


async def add_person(hass, entry, user, data):
    result = await choose_user(hass, entry, user)
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], data
    )
    if result.get("step_id") != "check":
        return result
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {}
    )
    await hass.async_block_till_done()
    return result


def filled(result):
    return {
        str(key): key.description["suggested_value"]
        for key in result["data_schema"].schema
        if key.description
    }


async def test_fields_are_filled_from_the_users_phone(hass, anna, bo):
    phone(hass, anna, "pixel", UUID_1)
    phone(hass, bo, "galaxy", UUID_2)
    hass.states.async_set("sensor.galaxy_wi_fi_connection", "HomeNet")
    hass.states.async_set("binary_sensor.front", "off", {"device_class": "door"})
    hass.states.async_set("lock.front", "locked")
    async_mock_service(hass, "notify", "mobile_app_galaxy")
    entry = await add_integration(hass)

    values = filled(await choose_user(hass, entry, bo))
    assert values["name"] == "Bo"
    assert values["beacon_uuid"] == UUID_2
    assert values["phone_tracker"] == "device_tracker.galaxy"
    assert values["zone"] == "zone.home"
    assert values["ssid"] == "HomeNet"
    assert values["notify_service"] == "mobile_app_galaxy"
    assert values["lock"] == "lock.front"
    assert values["door_sensor"] == ["binary_sensor.front"]


async def test_each_user_has_own_settings_and_sensors(hass, anna, bo):
    entry = await add_integration(hass)
    await add_person(hass, entry, anna, INPUT)

    result = await add_person(hass, entry, bo, {**INPUT, "name": "Bo"})
    assert result["errors"] == {"beacon_uuid": "phone_in_use"}
    result = await add_person(hass, entry, bo, {**INPUT, "beacon_uuid": UUID_2})
    assert result["errors"] == {"name": "name_in_use"}
    result = await add_person(
        hass, entry, bo, {**INPUT, "name": "Bo", "beacon_uuid": UUID_2, "silence": 200}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY

    for name, user in (("anna", anna), ("bo", bo)):
        assert hass.states.get(f"sensor.{name}_presence").state == "home"
        assert hass.states.get(f"sensor.{name}_presence").name == f"{name.title()} presence"
        presence = hass.states.get(f"sensor.{name}_presence")
        assert presence.attributes["user_id"] == user.id
        assert presence.attributes["doors"][0]["entity_id"] == "binary_sensor.front"
        assert hass.states.get(f"sensor.{name}_presence_details") is None
    assert [c.machine.timing.silence for c in entry.runtime_data.values()] == [120, 200]

    subentry = next(iter(entry.subentries.values()))
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "person"),
        context={"source": "reconfigure", "subentry_id": subentry.subentry_id},
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"user_id": anna.id}
    )
    assert filled(result)["silence"] == 120
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {**INPUT, "silence": 150}
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {}
    )
    await hass.async_block_till_done()
    assert result["reason"] == "reconfigure_successful"
    assert [c.machine.timing.silence for c in entry.runtime_data.values()] == [150, 200]
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_a_setup_can_be_deleted(hass, anna, bo):
    entry = await add_integration(hass)
    await add_person(hass, entry, anna, INPUT)
    await add_person(hass, entry, bo, {**INPUT, "name": "Bo", "beacon_uuid": UUID_2})
    first = next(iter(entry.subentries))

    assert hass.config_entries.async_remove_subentry(entry, first)
    await hass.async_block_till_done()

    registry = er.async_get(hass)
    assert hass.states.get("sensor.anna_presence") is None
    assert registry.async_get("sensor.anna_presence") is None
    assert hass.states.get("sensor.bo_presence").state == "home"
    assert len(entry.runtime_data) == 1
    # The user is free to be set up again.
    result = await add_person(hass, entry, anna, INPUT)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_unlock_needs_a_lock(hass, anna):
    entry = await add_integration(hass)
    result = await add_person(
        hass, entry, anna, {k: v for k, v in INPUT.items() if k != "lock"}
    )
    assert result["errors"] == {"lock": "lock_required"}
    assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize(
    ("dry_run", "unlock"), [(True, True), (False, True), (False, False)]
)
async def test_return(hass, anna, monkeypatch, dry_run, unlock):
    calls = async_mock_service(hass, "lock", "unlock")
    events = []
    hass.bus.async_listen("home_or_away_unlock", events.append)
    entry = await add_integration(hass)
    await add_person(
        hass, entry, anna, {**INPUT, "dry_run": dry_run, "unlock_when_home": unlock}
    )
    controller = next(iter(entry.runtime_data.values()))

    controller.machine.state = "away_nearby"
    controller.machine.armed = True
    controller.machine._left_at -= 60
    controller._evaluate()
    await hass.async_block_till_done()
    assert hass.states.get("sensor.anna_presence").state == "nearby"
    changes = []
    hass.bus.async_listen("home_or_away_changed", changes.append)

    heard = SimpleNamespace(time=time.monotonic(), rssi=-60, source="shelly")
    monkeypatch.setattr(
        "custom_components.home_or_away.controller.last_heard", lambda *_: heard
    )
    controller._evaluate()
    await hass.async_block_till_done()

    presence = hass.states.get("sensor.anna_presence")
    assert presence.state == "home"
    assert presence.attributes["reason"] == "Bluetooth heard again (-60 dBm)"
    # The logbook links the change to its explanation through the context.
    [change] = changes
    assert change.data["entity_id"] == "sensor.anna_presence"
    assert change.context.id == presence.context.id
    assert len(events) == (0 if dry_run else 1)
    assert all(e.data["name"] == "Anna" for e in events)
    assert len(calls) == (1 if unlock and not dry_run else 0)
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_old_setups_become_one_person_each(hass, anna):
    phone(hass, anna, "pixel", UUID_1)
    registry = er.async_get(hass)
    old = MockConfigEntry(
        domain=DOMAIN,
        version=1,
        title="Home Or Away",
        data={**INPUT, "phone_tracker": "device_tracker.pixel", "leave_window": 180},
    )
    other = MockConfigEntry(
        domain=DOMAIN, version=1, title="Bo", data={**INPUT, "beacon_uuid": UUID_2}
    )
    old.add_to_hass(hass)
    other.add_to_hass(hass)
    registry.async_get_or_create(
        "sensor",
        DOMAIN,
        old.entry_id,
        config_entry=old,
        suggested_object_id="home_or_away",
    )

    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done()

    [entry] = hass.config_entries.async_entries(DOMAIN)
    assert entry.version == 2
    people = {s.title: s.unique_id for s in entry.subentries.values()}
    assert people == {"Anna": anna.id, "Bo": None}
    assert hass.states.get("sensor.anna_presence")
    assert hass.states.get("sensor.bo_presence")
    assert registry.async_get("sensor.home_or_away") is None
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_old_detail_sensor_is_removed(hass, anna):
    entry = await add_integration(hass)
    await add_person(hass, entry, anna, INPUT)
    registry = er.async_get(hass)
    subentry_id = next(iter(entry.subentries))
    registry.async_get_or_create(
        "sensor",
        DOMAIN,
        f"{subentry_id}_state",
        config_entry=entry,
        config_subentry_id=subentry_id,
        suggested_object_id="anna_presence_details",
    )

    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()

    assert registry.async_get("sensor.anna_presence_details") is None
    assert hass.states.get("sensor.anna_presence").state == "home"
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_times_come_from_history(hass, anna):
    for state in ("off", "on", "off"):
        hass.states.async_set("binary_sensor.front", state)
        await hass.async_block_till_done()
    for name in ("Elsewhere", "HomeNet", "unavailable", "HomeNet"):
        hass.states.async_set("sensor.wifi", name)
        await hass.async_block_till_done()
    hass.states.async_set("binary_sensor.back", "off")
    await async_wait_recording_done(hass)

    entry = await add_integration(hass)
    await add_person(
        hass, entry, anna, {**INPUT, "wifi_entity": "sensor.wifi", "ssid": "HomeNet"}
    )
    controller = next(iter(entry.runtime_data.values()))
    # Wi-Fi is first read by the once-a-second check.
    controller._evaluate()
    await hass.async_block_till_done()
    attributes = hass.states.get("sensor.anna_presence").attributes
    assert attributes["last_door_opened"]
    assert attributes["wifi_since"]

    # Another door has its own history: here none yet.
    assert await last_opened(hass, ["binary_sensor.back"]) is None
    # No earlier different state: we do not know since when.
    assert await unchanged_since(
        hass, "binary_sensor.back", lambda state: state.state == "off"
    ) == (True, None)
    assert controller.last_door == attributes["last_door_opened"]
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_zone_time_comes_from_the_tracker_history(hass, anna):
    assert await async_setup_component(hass, "zone", {})
    home = {"latitude": hass.config.latitude, "longitude": hass.config.longitude}
    away = {**home, "latitude": hass.config.latitude + 1}
    # The state stays the same: only the position says where the phone is.
    for position in (away, home, {**home, "gps_accuracy": 5}):
        hass.states.async_set("device_tracker.phone", "unknown_place", position)
        await hass.async_block_till_done()
    came_in = hass.states.get("device_tracker.phone").last_updated
    await async_wait_recording_done(hass)

    entry = await add_integration(hass)
    await add_person(
        hass,
        entry,
        anna,
        {**INPUT, "phone_tracker": "device_tracker.phone", "zone": "zone.home"},
    )
    controller = next(iter(entry.runtime_data.values()))
    controller._evaluate()
    await hass.async_block_till_done()

    attributes = hass.states.get("sensor.anna_presence").attributes
    assert attributes["inside_zone"] is True
    # Since the first position inside, not the latest update.
    assert attributes["zone_since"]
    assert attributes["zone_since"] < came_in.isoformat()
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_phone_check(hass, anna):
    sent = async_mock_service(hass, "notify", "mobile_app_galaxy")
    hass.states.async_set("sensor.wifi", "HomeNet")
    entry = await add_integration(hass)
    await add_person(
        hass,
        entry,
        anna,
        {
            **INPUT,
            "wifi_entity": "sensor.wifi",
            "ssid": "HomeNet",
            "notify_service": "mobile_app_galaxy",
        },
    )

    async def check(start):
        await hass.services.async_call(
            DOMAIN,
            "phone_check",
            {"entity_id": "sensor.anna_presence", "start": start},
            blocking=True,
        )
        await hass.async_block_till_done()
        return hass.states.get("sensor.anna_presence").attributes["phone_check"]

    assert (await check(True))["running"]
    assert sent[-1].data["message"] == "command_update_sensors"

    hass.states.async_set("sensor.wifi", "<not connected>")
    await hass.async_block_till_done()
    hass.states.async_set("sensor.wifi", "<not connected>")
    await hass.async_block_till_done()
    log = hass.states.get("sensor.anna_presence").attributes["phone_check"]
    assert [u["changed"] for u in log["calls"][0]["updates"]] == [True, False]

    assert not (await check(False))["running"]
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_card_is_served(hass, hass_client):
    assert await async_setup_component(hass, DOMAIN, {})
    client = await hass_client()
    response = await client.get("/home_or_away/card.js")
    assert response.status == 200
    assert "home-or-away-diagnostics" in await response.text()


async def test_unlock_is_timed_in_the_activity_log(hass, anna):
    async_mock_service(hass, "lock", "unlock")
    hass.states.async_set("lock.front", "locked")
    notes = []
    hass.bus.async_listen("home_or_away_note", notes.append)
    entry = await add_integration(hass)
    await add_person(
        hass, entry, anna, {**INPUT, "dry_run": False, "unlock_when_home": True}
    )
    controller = next(iter(entry.runtime_data.values()))

    await controller._async_unlock(-60)
    hass.states.async_set("lock.front", "unlocked")
    await hass.async_block_till_done()

    messages = [note.data["message"] for note in notes]
    assert any(m.startswith("Sent unlock to") for m in messages)
    assert any("reports unlocked 0 s after" in m for m in messages)
    assert notes[-1].data["entity_id"] == "sensor.anna_presence"
    assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize("lock_reports", [True, False])
async def test_an_opened_door_confirms_the_unlock(
    hass, anna, monkeypatch, lock_reports
):
    async_mock_service(hass, "lock", "unlock")
    hass.states.async_set("lock.front", "locked")
    hass.states.async_set("binary_sensor.front", "off")
    notes = []
    hass.bus.async_listen("home_or_away_note", notes.append)
    entry = await add_integration(hass)
    await add_person(
        hass, entry, anna, {**INPUT, "dry_run": False, "unlock_when_home": True}
    )
    controller = next(iter(entry.runtime_data.values()))
    sent = []

    async def notify(message, *args, **kwargs):
        sent.append(message)

    monkeypatch.setattr(controller, "_async_notify", notify)

    # A door that opens without an unlock says nothing about the lock.
    hass.states.async_set("binary_sensor.front", "on")
    await hass.async_block_till_done()
    hass.states.async_set("binary_sensor.front", "off")
    await hass.async_block_till_done()
    assert sent == []

    await controller._async_unlock(-60)
    assert sent == []
    for state in ("on", "off", "on"):
        hass.states.async_set("binary_sensor.front", state)
        await hass.async_block_till_done()
    assert sent == ["Door unlocked"]

    if lock_reports:
        hass.states.async_set("lock.front", "unlocked")
    else:
        await controller._lock_silent(None)
    await hass.async_block_till_done()

    assert sent == ["Door unlocked"]
    messages = [note.data["message"] for note in notes]
    assert sum("before the lock reported unlocked" in m for m in messages) == 1
    late = "reports unlocked 0 s after" if lock_reports else "has not reported"
    assert any(late in m for m in messages)

    # The next unlock starts afresh.
    hass.states.async_set("lock.front", "locked")
    await hass.async_block_till_done()
    await controller._async_unlock(-60)
    hass.states.async_set("lock.front", "unlocked")
    await hass.async_block_till_done()
    assert sent == ["Door unlocked"] * 2
    assert await hass.config_entries.async_unload(entry.entry_id)


OUTSIDE = {"latitude": 10.0, "longitude": 10.0, "gps_accuracy": 10}


async def with_transmitter(hass, anna):
    phone(hass, anna, "pixel", UUID_1)
    hass.states.async_set(
        "zone.block", "0", {"latitude": 55.0, "longitude": 12.0, "radius": 100}
    )
    calls = async_mock_service(hass, "notify", "mobile_app_pixel")
    entry = await add_integration(hass)
    await add_person(
        hass,
        entry,
        anna,
        {
            **INPUT,
            "phone_tracker": "device_tracker.pixel",
            "zone": "zone.block",
            "notify_service": "mobile_app_pixel",
            "control_transmitter": True,
        },
    )
    calls.clear()
    return entry, next(iter(entry.runtime_data.values())), calls


async def test_the_transmitter_is_asked_until_the_phone_is_heard(
    hass, anna, monkeypatch
):
    entry, controller, calls = await with_transmitter(hass, anna)
    controller.machine.state = "away"
    controller.machine.by_zone = True
    hass.states.async_set("device_tracker.pixel", "not_home", OUTSIDE)
    await hass.async_block_till_done()
    assert [c.data["data"]["command"] for c in calls] == ["turn_off"]

    # Back in the zone: asked at once, before the position has settled.
    calls.clear()
    hass.states.async_set(
        "device_tracker.pixel", "home", {**OUTSIDE, "latitude": 55.0, "longitude": 12.0}
    )
    await hass.async_block_till_done()
    assert controller.machine.state == "away"
    assert [c.data["data"] for c in calls] == [
        {"command": "turn_on", "priority": "high", "ttl": 0}
    ]
    controller._evaluate()
    await hass.async_block_till_done()
    assert len(calls) == 1
    controller._transmitter_retry_at = 0
    controller._evaluate()
    await hass.async_block_till_done()
    assert len(calls) == 2

    heard = SimpleNamespace(time=time.monotonic(), rssi=-60, source="shelly")
    monkeypatch.setattr(
        "custom_components.home_or_away.controller.last_heard", lambda *_: heard
    )
    controller._evaluate()
    controller._transmitter_retry_at = 0
    controller._evaluate()
    await hass.async_block_till_done()
    commands = [c for c in calls if c.data["message"] == "command_ble_transmitter"]
    assert len(commands) == 2
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_a_restored_position_is_not_a_report(hass, anna):
    entry, controller, _ = await with_transmitter(hass, anna)
    hass.states.async_set("device_tracker.pixel", "unavailable")
    hass.states.async_set("device_tracker.pixel", "not_home", OUTSIDE)
    await hass.async_block_till_done()
    assert controller.inside is False
    assert controller._position_at is None
    # The same position sent again is one.
    hass.states.async_set("device_tracker.pixel", "not_home", OUTSIDE)
    await hass.async_block_till_done()
    assert controller._position_at is not None
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_signal_changes_are_not_all_published(hass, anna, monkeypatch):
    entry = await add_integration(hass)
    await add_person(hass, entry, anna, INPUT)
    controller = next(iter(entry.runtime_data.values()))
    heard = SimpleNamespace(time=time.monotonic(), rssi=-60, source="shelly")
    monkeypatch.setattr(
        "custom_components.home_or_away.controller.last_heard", lambda *_: heard
    )
    controller._evaluate()

    def shown():
        return hass.states.get("sensor.anna_presence").attributes["ble_signal"]

    assert shown() == -60
    heard.rssi = -70
    controller._evaluate()
    assert shown() == -60
    controller._live_at = 0
    controller._evaluate()
    assert shown() == -70
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_history_errors_do_not_stop_the_start(hass, anna, monkeypatch):
    async def broken(*_):
        raise RuntimeError

    monkeypatch.setattr(
        "custom_components.home_or_away.controller.last_opened", broken
    )
    entry = await add_integration(hass)
    await add_person(hass, entry, anna, INPUT)
    assert hass.states.get("sensor.anna_presence").state == "home"
    assert await hass.config_entries.async_unload(entry.entry_id)
