"""The Wi-Fi name list, read from a real recorder database."""

from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)

from custom_components.home_or_away.wifi import recent_networks


async def test_recent_networks(hass):
    for name in ("Work", "<not connected>", "Home", "unavailable"):
        hass.states.async_set("sensor.phone_wi_fi_connection", name)
        await hass.async_block_till_done()
    await async_wait_recording_done(hass)

    assert await recent_networks(hass, None) == ["Home", "Work"]
