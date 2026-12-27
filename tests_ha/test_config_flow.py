"""The setup form, run inside a real Home Assistant."""

import logging
import time
from types import SimpleNamespace

import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_mock_service,
)

from homeassistant.config_entries import SOURCE_USER
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.setup import async_setup_component

DOMAIN = "home_or_away"

INPUT = {
    "name": "Anna",
    "door_sensor": ["binary_sensor.front", "binary_sensor.hall"],
    "lock": "lock.front",
    "beacon_uuid": "00000000-0000-0000-0000-000000000001",
    "phone_tracker": "device_tracker.phone",
    "zone": "zone.home",
    "door_watch": 60,
    "door_silence": 10,
    "silence": 120,
    "wifi_silence": 30,
    "min_away": 30,
    "door_memory": 300,
    "away_after": 600,
    "min_rssi": -100,
    "dry_run": True,
    "control_transmitter": False,
    "unlock_when_home": True,
}


@pytest.fixture(autouse=True)
def _setup(enable_custom_integrations, enable_bluetooth):
    """Load this integration with Bluetooth faked."""


async def start(hass, data):
    """Pick the phone, then fill in the rest. Returns the result of the latter."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"beacon_uuid": data["beacon_uuid"]}
    )
    rest = {k: v for k, v in data.items() if k != "beacon_uuid"}
    return await hass.config_entries.flow.async_configure(result["flow_id"], rest)


async def test_setup_checks_devices_then_saves(hass):
    hass.states.async_set("binary_sensor.front", "off", {"device_class": "door"})
    hass.states.async_set("binary_sensor.hall", "unavailable")
    hass.states.async_set("lock.front", "locked")
    hass.states.async_set("device_tracker.phone", "home")

    result = await start(hass, INPUT)
    assert result["step_id"] == "check"
    report = result["description_placeholders"]["report"]
    assert "✅ front: closed" in report
    assert "⚠️ hall: unavailable" in report
    assert "Phone beacon: not heard" in report

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert hass.states.get("sensor.home_or_away_anna").state == "home"

    entry = result["result"]
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {**INPUT, "door_sensor": ["binary_sensor.front"]}
    )
    assert result["step_id"] == "check"
    result = await hass.config_entries.options.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_needs_a_sensor(hass):
    result = await start(hass, {**INPUT, "door_sensor": []})
    assert result["errors"] == {"door_sensor": "no_sensor"}


async def test_lists_phone_and_fills_in_the_rest(hass):
    uuid = INPUT["beacon_uuid"]
    hass.states.async_set(
        "sensor.pixel_ble_transmitter",
        "Transmitting",
        {
            "id": f"{uuid}_100_1",
            "friendly_name": "Pixel BLE transmitter",
            "Transmitting power": "high",
            "Advertise mode": "lowPower",
        },
    )
    hass.states.async_set("device_tracker.pixel", "home")
    hass.states.async_set("sensor.pixel_wi_fi_connection", "HomeNet")
    hass.states.async_set(
        "person.anna", "home", {"device_trackers": ["device_tracker.pixel"]}
    )
    hass.states.async_set("binary_sensor.front", "off", {"device_class": "door"})
    hass.states.async_set("lock.front", "locked")
    async_mock_service(hass, "notify", "mobile_app_pixel")

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    fields = {str(key): value for key, value in result["data_schema"].schema.items()}
    assert [o["label"] for o in fields["beacon_uuid"].config["options"]] == [
        f"Pixel BLE transmitter ({uuid})"
    ]
    assert fields["beacon_uuid"].config["custom_value"] is False

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"beacon_uuid": uuid}
    )
    assert result["step_id"] == "devices"
    filled = {
        str(key): key.description["suggested_value"]
        for key in result["data_schema"].schema
        if key.description
    }
    assert filled["name"] == "anna"
    assert filled["phone_tracker"] == "device_tracker.pixel"
    assert filled["zone"] == "zone.home"
    assert filled["wifi_entity"] == "sensor.pixel_wi_fi_connection"
    assert filled["ssid"] == "HomeNet"
    assert filled["notify_service"] == "mobile_app_pixel"
    assert filled["lock"] == "lock.front"
    assert filled["door_sensor"] == ["binary_sensor.front"]
    assert filled["silence"] == 120


async def test_two_people(hass):
    second = {
        **INPUT,
        "name": "Bo",
        "beacon_uuid": "00000000-0000-0000-0000-000000000002",
    }
    for data in (INPUT, second):
        result = await start(hass, data)
        await hass.config_entries.flow.async_configure(result["flow_id"], {})
    await hass.async_block_till_done()
    for name in ("anna", "bo"):
        assert hass.states.get(f"sensor.home_or_away_{name}").state == "home"
        assert hass.states.get(f"sensor.home_or_away_{name}_presence")

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"beacon_uuid": INPUT["beacon_uuid"]}
    )
    assert result["errors"] == {"beacon_uuid": "phone_in_use"}
    for entry in hass.config_entries.async_entries(DOMAIN):
        assert await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize("dry_run", [True, False])
async def test_return_without_lock(hass, monkeypatch, caplog, dry_run):
    """The unlock event, the log and the diagnostics."""
    hass.states.async_set("binary_sensor.front", "off", {"device_class": "door"})
    events = []
    hass.bus.async_listen("home_or_away_unlock", events.append)
    data = {
        **{k: v for k, v in INPUT.items() if k != "lock"},
        "door_sensor": ["binary_sensor.front"],
        "unlock_when_home": False,
        "dry_run": dry_run,
        "verbose": True,
    }
    result = await start(hass, data)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    await hass.async_block_till_done()
    entry = result["result"]
    controller = entry.runtime_data

    heard = SimpleNamespace(time=time.monotonic(), rssi=-60, source="shelly")
    monkeypatch.setattr(
        "custom_components.home_or_away.controller.last_heard", lambda *_: heard
    )
    controller.machine.state = "away"
    controller.machine.armed = True
    controller.machine._left_at -= 60
    controller._evaluate()
    await hass.async_block_till_done()
    assert hass.states.get("sensor.home_or_away_anna_presence").state == "home"
    await hass.async_block_till_done()

    assert len(events) == (0 if dry_run else 1)
    assert ("Dry run, not unlocking" if dry_run else "Phone is back") in caplog.text
    attributes = hass.states.get("sensor.home_or_away_anna").attributes
    assert attributes["ble_signal"] == -60
    assert attributes["doors"] == {"front": "closed"}
    assert attributes["lock_state"] is None

    assert await hass.config_entries.async_unload(entry.entry_id)
    logging.getLogger("custom_components.home_or_away.controller").setLevel(0)


async def test_unlock_needs_a_lock(hass):
    result = await start(hass, {k: v for k, v in INPUT.items() if k != "lock"})
    assert result["errors"] == {"lock": "lock_required"}


@pytest.mark.parametrize("unlock", [True, False])
async def test_unlocks_only_when_asked(hass, monkeypatch, unlock):
    calls = async_mock_service(hass, "lock", "unlock")
    data = {
        **INPUT,
        "door_sensor": ["binary_sensor.front"],
        "unlock_when_home": unlock,
        "dry_run": False,
    }
    result = await start(hass, data)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    await hass.async_block_till_done()
    controller = result["result"].runtime_data

    controller.machine.state = "away_nearby"
    controller.machine.armed = True
    controller.machine._left_at -= 60
    controller._evaluate()
    await hass.async_block_till_done()
    assert hass.states.get("sensor.home_or_away_anna_presence").state == "nearby"

    heard = SimpleNamespace(time=time.monotonic(), rssi=-60, source="shelly")
    monkeypatch.setattr(
        "custom_components.home_or_away.controller.last_heard", lambda *_: heard
    )
    controller._evaluate()
    await hass.async_block_till_done()
    presence = hass.states.get("sensor.home_or_away_anna_presence")
    assert presence.state == "home"
    assert presence.attributes["arrived_by"] == "bluetooth"
    assert len(calls) == (1 if unlock else 0)

    assert await hass.config_entries.async_unload(result["result"].entry_id)


async def test_card_is_served(hass, hass_client):
    assert await async_setup_component(hass, DOMAIN, {})
    client = await hass_client()
    response = await client.get("/home_or_away/card.js")
    assert response.status == 200
    assert "home-or-away-diagnostics" in await response.text()


async def test_old_settings_get_the_new_defaults(hass):
    """An entry saved by 0.7 has no timing settings."""
    old = {
        k: v
        for k, v in INPUT.items()
        if k
        not in (
            "door_watch",
            "door_silence",
            "silence",
            "wifi_silence",
            "min_away",
            "door_memory",
            "away_after",
        )
    }
    entry = MockConfigEntry(
        domain=DOMAIN, data={**old, "leave_window": 180, "ble_timeout": 60}
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    result = await hass.config_entries.options.async_init(entry.entry_id)
    suggested = {
        str(key): (key.description or {}).get("suggested_value")
        for key in result["data_schema"].schema
    }
    assert suggested["silence"] == 120
    assert await hass.config_entries.async_unload(entry.entry_id)
