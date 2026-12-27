"""Setup and options forms."""

from __future__ import annotations

from typing import Any
from uuid import UUID

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import selector

from .beacon import transmitters
from .const import (
    CONF_AWAY_AFTER,
    CONF_BEACON,
    CONF_DOOR_MEMORY,
    CONF_DOOR_SILENCE,
    CONF_DOOR_WATCH,
    CONF_MIN_AWAY,
    CONF_SILENCE,
    CONF_WIFI_SILENCE,
    CONF_DOOR,
    CONF_DRY_RUN,
    CONF_LOCK,
    CONF_MIN_RSSI,
    CONF_NOTIFY,
    CONF_SSID,
    CONF_TRACKER,
    CONF_TRANSMITTER,
    CONF_UNLOCK,
    CONF_VERBOSE,
    CONF_WIFI,
    CONF_ZONE,
    DEFAULTS,
    DOMAIN,
)
from .status import report
from .wifi import recent_networks


def _entity(domain: str | list[str]) -> selector.EntitySelector:
    return selector.EntitySelector(selector.EntitySelectorConfig(domain=domain))


def _number(low: int, high: int, unit: str) -> vol.All:
    return vol.All(
        selector.NumberSelector(
            selector.NumberSelectorConfig(
                min=low,
                max=high,
                unit_of_measurement=unit,
                mode=selector.NumberSelectorMode.BOX,
            )
        ),
        vol.Coerce(int),
    )


def _phone(hass: HomeAssistant, current: str | None) -> selector.Selector | type:
    """List phones by name and UUID, or ask for the UUID when none are found."""
    phones = {
        uuid: f"{state.name} ({uuid})" for uuid, state in transmitters(hass).items()
    }
    if not phones:
        return str
    # Keep a saved phone selectable while its transmitter is off.
    if current:
        phones.setdefault(current, current)
    return selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=[
                selector.SelectOptionDict(value=value, label=label)
                for value, label in phones.items()
            ],
            # With custom values HA shows the bare UUID instead of the label.
            custom_value=False,
            mode=selector.SelectSelectorMode.DROPDOWN,
        )
    )


def _schema(
    hass: HomeAssistant, networks: list[str], phone: str | None
) -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(CONF_DOOR): selector.EntitySelector(
                selector.EntitySelectorConfig(
                    domain="binary_sensor",
                    device_class=["door", "window", "opening", "garage_door"],
                    multiple=True,
                )
            ),
            vol.Optional(CONF_LOCK): _entity("lock"),
            vol.Required(CONF_UNLOCK, default=False): bool,
            vol.Required(CONF_BEACON): _phone(hass, phone),
            vol.Optional(CONF_TRACKER): _entity("device_tracker"),
            vol.Optional(CONF_ZONE): _entity("zone"),
            vol.Optional(CONF_WIFI): _entity(["sensor", "binary_sensor", "device_tracker"]),
            vol.Optional(CONF_SSID): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=networks,
                    custom_value=True,
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
            vol.Optional(CONF_NOTIFY): str,
            vol.Required(CONF_DOOR_WATCH): _number(20, 600, "s"),
            vol.Required(CONF_DOOR_SILENCE): _number(5, 60, "s"),
            vol.Required(CONF_SILENCE): _number(30, 900, "s"),
            vol.Required(CONF_WIFI_SILENCE): _number(10, 900, "s"),
            vol.Required(CONF_MIN_AWAY): _number(0, 600, "s"),
            vol.Required(CONF_DOOR_MEMORY): _number(30, 1800, "s"),
            vol.Required(CONF_AWAY_AFTER): _number(120, 7200, "s"),
            vol.Required(CONF_MIN_RSSI): _number(-100, -30, "dBm"),
            vol.Required(CONF_DRY_RUN): bool,
            vol.Required(CONF_TRANSMITTER): bool,
            vol.Required(CONF_VERBOSE, default=False): bool,
        }
    )


def _suggested(hass: HomeAssistant) -> dict[str, Any]:
    """Defaults, with the phone filled in when there is only one."""
    phones = list(transmitters(hass))
    return {**DEFAULTS, **({CONF_BEACON: phones[0]} if len(phones) == 1 else {})}


def _errors(user_input: dict[str, Any]) -> dict[str, str]:
    errors = {}
    if not user_input[CONF_DOOR]:
        errors[CONF_DOOR] = "no_sensor"
    if user_input[CONF_UNLOCK] and not user_input.get(CONF_LOCK):
        errors[CONF_LOCK] = "lock_required"
    # A sensor gives a network name, which means nothing without ours.
    if user_input.get(CONF_WIFI, "").startswith("sensor.") and not user_input.get(
        CONF_SSID
    ):
        errors[CONF_SSID] = "ssid_required"
    try:
        UUID(user_input[CONF_BEACON])
    except ValueError:
        errors[CONF_BEACON] = "invalid_uuid"
    if user_input[CONF_TRANSMITTER] and not (
        user_input.get(CONF_TRACKER) and user_input.get(CONF_ZONE)
    ):
        errors[CONF_TRANSMITTER] = "location_required"
    if user_input[CONF_TRANSMITTER] and not user_input.get(CONF_NOTIFY):
        errors[CONF_NOTIFY] = "notify_required"
    for shorter in (CONF_DOOR_SILENCE, CONF_WIFI_SILENCE):
        if user_input[shorter] > user_input[CONF_SILENCE]:
            errors[shorter] = "longer_than_silence"
    if user_input[CONF_AWAY_AFTER] < user_input[CONF_SILENCE]:
        errors[CONF_AWAY_AFTER] = "shorter_than_silence"
    return errors


class HomeOrAwayConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1
    _data: dict[str, Any]

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None and not (errors := _errors(user_input)):
            self._data = user_input
            return await self.async_step_check()
        current = user_input or _suggested(self.hass)
        networks = await recent_networks(self.hass, current.get(CONF_WIFI))
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                _schema(self.hass, networks, current.get(CONF_BEACON)), current
            ),
            errors=errors,
        )

    async def async_step_check(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show what is active. Submitting saves, whatever the result."""
        if user_input is not None:
            return self.async_create_entry(title="Home Or Away", data=self._data)
        return self.async_show_form(
            step_id="check",
            data_schema=vol.Schema({}),
            description_placeholders={"report": report(self.hass, self._data)},
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return HomeOrAwayOptionsFlow()


class HomeOrAwayOptionsFlow(OptionsFlow):
    _data: dict[str, Any]

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None and not (errors := _errors(user_input)):
            self._data = user_input
            return await self.async_step_check()
        # Defaults first: settings added since the entry was saved are missing.
        current = user_input or {
            **DEFAULTS,
            **(self.config_entry.options or self.config_entry.data),
        }
        networks = await recent_networks(self.hass, current.get(CONF_WIFI))
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                _schema(self.hass, networks, current.get(CONF_BEACON)), current
            ),
            errors=errors,
        )

    async def async_step_check(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=self._data)
        return self.async_show_form(
            step_id="check",
            data_schema=vol.Schema({}),
            description_placeholders={"report": report(self.hass, self._data)},
        )
