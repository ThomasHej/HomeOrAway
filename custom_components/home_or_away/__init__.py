"""Home Or Away: unlock the door when your phone comes back."""

from __future__ import annotations

from pathlib import Path
from types import MappingProxyType

from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import config_validation as cv, entity_registry as er
from homeassistant.helpers.typing import ConfigType
from homeassistant.loader import async_get_integration
from homeassistant.util import slugify

from .const import (
    CONF_NAME,
    CONF_TRACKER,
    CONF_USER,
    DOMAIN,
    SUBENTRY_PERSON,
)
from .controller import Controller
from .defaults import user_for_tracker

PLATFORMS = [Platform.SENSOR]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
CARD_URL = f"/{DOMAIN}/card.js"

# One controller per person, by subentry id.
type HomeOrAwayEntry = ConfigEntry[dict[str, Controller]]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Serve the dashboard card and convert old setups."""
    path = Path(__file__).parent / "frontend" / "card.js"
    await hass.http.async_register_static_paths(
        [StaticPathConfig(CARD_URL, str(path), False)]
    )
    if "frontend" in hass.config.components:
        from homeassistant.components.frontend import add_extra_js_url

        # The version in the URL makes browsers fetch an updated card.
        version = (await async_get_integration(hass, DOMAIN)).version
        add_extra_js_url(hass, f"{CARD_URL}?v={version}")
    await _async_convert(hass)
    return True


async def _async_convert(hass: HomeAssistant) -> None:
    """Up to 0.10 every phone was an entry. Now it is a person in one entry."""
    entries = hass.config_entries.async_entries(DOMAIN)
    old = [entry for entry in entries if entry.version == 1]
    if not old:
        return
    main = next((entry for entry in entries if entry.version > 1), old[0])
    registry = er.async_get(hass)
    for entry in old:
        conf = dict(entry.options or entry.data)
        user = await user_for_tracker(hass, conf.get(CONF_TRACKER))
        title = user.name.split()[0] if user else entry.title
        conf |= {CONF_NAME: title, CONF_USER: user.id if user else None}
        for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
            registry.async_remove(entity.entity_id)
        hass.config_entries.async_add_subentry(
            main,
            ConfigSubentry(
                data=MappingProxyType(conf),
                subentry_type=SUBENTRY_PERSON,
                title=title,
                unique_id=user.id if user else None,
            ),
        )
        if entry is not main:
            await hass.config_entries.async_remove(entry.entry_id)
    hass.config_entries.async_update_entry(
        main, title="Home Or Away", data={}, options={}, version=2
    )


@callback
def _rename_detail_sensors(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """0.11 and 0.12 called them sensor.<name>_home_or_away."""
    registry = er.async_get(hass)
    for subentry in entry.subentries.values():
        entity_id = registry.async_get_entity_id(
            "sensor", DOMAIN, f"{subentry.subentry_id}_state"
        )
        name = slugify(subentry.title)
        new_id = f"sensor.{name}_presence_details"
        # Leave ids the user has chosen, and never take one that is in use.
        if entity_id == f"sensor.{name}_home_or_away" and not registry.async_get(
            new_id
        ):
            registry.async_update_entity(entity_id, new_entity_id=new_id)


async def async_setup_entry(hass: HomeAssistant, entry: HomeOrAwayEntry) -> bool:
    _rename_detail_sensors(hass, entry)
    controllers = {}
    for subentry in entry.subentries.values():
        controller = Controller(hass, subentry)
        await controller.async_start()
        controllers[subentry.subentry_id] = controller
    entry.runtime_data = controllers
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    # Also fires when a person is added, changed or removed.
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: HomeOrAwayEntry) -> bool:
    if unloaded := await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        for controller in entry.runtime_data.values():
            controller.async_stop()
    return unloaded


async def _async_reload(hass: HomeAssistant, entry: HomeOrAwayEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)
