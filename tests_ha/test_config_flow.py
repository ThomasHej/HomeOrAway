"""The setup form, run inside a real Home Assistant."""

import pytest

from homeassistant.config_entries import SOURCE_USER
from homeassistant.data_entry_flow import FlowResultType

DOMAIN = "home_or_away"

INPUT = {
    "door_sensor": ["binary_sensor.front", "binary_sensor.hall"],
    "lock": "lock.front",
    "beacon_uuid": "00000000-0000-0000-0000-000000000001",
    "phone_tracker": "device_tracker.phone",
    "zone": "zone.home",
    "leave_window": 180,
    "ble_timeout": 60,
    "min_rssi": -100,
    "dry_run": True,
    "control_transmitter": False,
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
    assert [o["value"] for o in fields["beacon_uuid"].config["options"]] == [uuid]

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
