"""Home Or Away: unlock the door when your phone comes back."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .controller import Controller

PLATFORMS = [Platform.SENSOR]

type HomeOrAwayEntry = ConfigEntry[Controller]


async def async_setup_entry(hass: HomeAssistant, entry: HomeOrAwayEntry) -> bool:
    controller = Controller(hass, entry)
    await controller.async_start()
    entry.runtime_data = controller
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: HomeOrAwayEntry) -> bool:
    if unloaded := await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        entry.runtime_data.async_stop()
    return unloaded


async def _async_reload(hass: HomeAssistant, entry: HomeOrAwayEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)
