"""Home Or Away: unlock the door when your phone comes back."""

from __future__ import annotations

from pathlib import Path
from types import MappingProxyType

import voluptuous as vol

from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv, entity_registry as er
from homeassistant.helpers.service import async_register_admin_service
from homeassistant.helpers.typing import ConfigType
from homeassistant.loader import async_get_integration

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
    _register_phone_check(hass)
    await _async_convert(hass)
    return True


@callback
def _register_phone_check(hass: HomeAssistant) -> None:
    """The card's test of how fast the phone answers."""

    async def phone_check(call: ServiceCall) -> None:
        entry = er.async_get(hass).async_get(call.data["entity_id"])
        for config_entry in hass.config_entries.async_loaded_entries(DOMAIN):
            for subentry_id, controller in config_entry.runtime_data.items():
                if entry and entry.unique_id == f"{subentry_id}_presence":
                    if call.data["start"]:
                        await controller.phone_check.async_start(call.data["interval"])
                    else:
                        controller.phone_check.stop()
                    return
        raise ServiceValidationError("Not a Home Or Away presence sensor")

    async_register_admin_service(
        hass,
        DOMAIN,
        "phone_check",
        phone_check,
        vol.Schema(
            {
                vol.Required("entity_id"): cv.entity_id,
                vol.Required("start"): cv.boolean,
                vol.Optional("interval", default=30): vol.All(
                    vol.Coerce(int), vol.Range(min=10, max=600)
                ),
            }
        ),
    )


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
def _remove_detail_sensors(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Up to 0.13 there was a second, detailed sensor per person."""
    registry = er.async_get(hass)
    for subentry_id in entry.subentries:
        if entity_id := registry.async_get_entity_id(
            "sensor", DOMAIN, f"{subentry_id}_state"
        ):
            registry.async_remove(entity_id)


async def async_setup_entry(hass: HomeAssistant, entry: HomeOrAwayEntry) -> bool:
    _remove_detail_sensors(hass, entry)
    controllers: dict[str, Controller] = {}
    try:
        for subentry in entry.subentries.values():
            controller = Controller(hass, subentry)
            await controller.async_start()
            controllers[subentry.subentry_id] = controller
    except Exception:
        # Do not leave the others running without their sensors.
        for controller in controllers.values():
            controller.async_stop()
        raise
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
    deleted = [
        controller
        for subentry_id, controller in entry.runtime_data.items()
        if subentry_id not in entry.subentries
    ]
    await hass.config_entries.async_reload(entry.entry_id)
    for controller in deleted:
        await controller.async_remove()
