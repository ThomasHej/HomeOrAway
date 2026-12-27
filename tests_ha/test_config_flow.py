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


async def test_setup_checks_devices_then_saves(hass):
    hass.states.async_set("binary_sensor.front", "off", {"device_class": "door"})
    hass.states.async_set("binary_sensor.hall", "unavailable")
    hass.states.async_set("lock.front", "locked")
    hass.states.async_set("device_tracker.phone", "home")

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], INPUT)
    assert result["step_id"] == "check"
    report = result["description_placeholders"]["report"]
    assert "✅ front: closed" in report
    assert "⚠️ hall: unavailable" in report
    assert "Phone beacon: not heard" in report

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert hass.states.get("sensor.home_or_away").state == "home"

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
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**INPUT, "door_sensor": []}
    )
    assert result["errors"] == {"door_sensor": "no_sensor"}


async def test_lists_phone_and_needs_no_location(hass):
    uuid = INPUT["beacon_uuid"]
    hass.states.async_set(
        "sensor.phone_ble_transmitter",
        "Transmitting",
        {
            "id": f"{uuid}_100_1",
            "Transmitting power": "high",
            "Advertise mode": "lowPower",
        },
    )
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    fields = {str(key): value for key, value in result["data_schema"].schema.items()}
    assert [o["label"] for o in fields["beacon_uuid"].config["options"]] == [
        f"phone ble transmitter ({uuid})"
    ]

    assert fields["beacon_uuid"].config["custom_value"] is False

    data = {k: v for k, v in INPUT.items() if k not in ("phone_tracker", "zone")}
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**data, "control_transmitter": True}
    )
    assert result["errors"]["control_transmitter"] == "location_required"

    result = await hass.config_entries.flow.async_configure(result["flow_id"], data)
    assert "set it to low latency" in result["description_placeholders"]["report"]
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    await hass.async_block_till_done()
    assert hass.states.get("sensor.home_or_away").state == "home"
    assert await hass.config_entries.async_unload(result["result"].entry_id)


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
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], data)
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
    assert hass.states.get("sensor.home_or_away_presence").state == "home"
    await hass.async_block_till_done()

    assert len(events) == (0 if dry_run else 1)
    assert ("Dry run, not unlocking" if dry_run else "Phone is back") in caplog.text
    attributes = hass.states.get("sensor.home_or_away").attributes
    assert attributes["ble_signal"] == -60
    assert attributes["doors"] == {"front": "closed"}
    assert attributes["lock_state"] is None

    assert await hass.config_entries.async_unload(entry.entry_id)
    logging.getLogger("custom_components.home_or_away.controller").setLevel(0)


async def test_unlock_needs_a_lock(hass):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {k: v for k, v in INPUT.items() if k != "lock"}
    )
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
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], data)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    await hass.async_block_till_done()
    controller = result["result"].runtime_data

    controller.machine.state = "away_nearby"
    controller.machine.armed = True
    controller.machine._left_at -= 60
    controller._evaluate()
    await hass.async_block_till_done()
    assert hass.states.get("sensor.home_or_away_presence").state == "nearby"

    heard = SimpleNamespace(time=time.monotonic(), rssi=-60, source="shelly")
    monkeypatch.setattr(
        "custom_components.home_or_away.controller.last_heard", lambda *_: heard
    )
    controller._evaluate()
    await hass.async_block_till_done()
    presence = hass.states.get("sensor.home_or_away_presence")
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
