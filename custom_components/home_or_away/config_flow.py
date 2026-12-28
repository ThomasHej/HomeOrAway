"""Setup forms: the integration, then one per user."""

from __future__ import annotations

from typing import Any
from uuid import UUID

import voluptuous as vol

from homeassistant.config_entries import (
    SOURCE_RECONFIGURE,
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    SubentryFlowResult,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import selector
from homeassistant.helpers.http import current_request

from .beacon import transmitters
from .const import (
    CONF_AWAY_AFTER,
    CONF_HOME_HOLD,
    CONF_ZONE_DELAY,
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
    CONF_NAME,
    CONF_NOTIFY,
    CONF_SSID,
    CONF_TRACKER,
    CONF_TRANSMITTER,
    CONF_USER,
    CONF_UNLOCK,
    CONF_VERBOSE,
    CONF_WIFI,
    CONF_ZONE,
    DEFAULTS,
    DOMAIN,
    SUBENTRY_PERSON,
)
from .defaults import DOOR_CLASSES, ha_users, phone_for_user, suggestions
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
            vol.Required(CONF_NAME): str,
            vol.Required(CONF_DOOR): selector.EntitySelector(
                selector.EntitySelectorConfig(
                    domain="binary_sensor",
                    device_class=DOOR_CLASSES,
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
            vol.Optional(CONF_NOTIFY): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=sorted(
                        name
                        for name in hass.services.async_services().get("notify", {})
                        if name.startswith("mobile_app_")
                    ),
                    custom_value=True,
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
            vol.Required(CONF_DOOR_WATCH): _number(20, 600, "s"),
            vol.Required(CONF_DOOR_SILENCE): _number(5, 60, "s"),
            vol.Required(CONF_SILENCE): _number(30, 900, "s"),
            vol.Required(CONF_WIFI_SILENCE): _number(10, 900, "s"),
            vol.Required(CONF_MIN_AWAY): _number(0, 600, "s"),
            vol.Required(CONF_DOOR_MEMORY): _number(30, 1800, "s"),
            vol.Required(CONF_AWAY_AFTER): _number(120, 7200, "s"),
            vol.Required(CONF_HOME_HOLD): _number(0, 600, "s"),
            vol.Required(CONF_ZONE_DELAY): _number(0, 600, "s"),
            vol.Required(CONF_MIN_RSSI): _number(-100, -30, "dBm"),
            vol.Required(CONF_DRY_RUN): bool,
            vol.Required(CONF_TRANSMITTER): bool,
            vol.Required(CONF_VERBOSE, default=False): bool,
        }
    )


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
    """Adds the integration. People are added to it afterwards."""

    VERSION = 2

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(title="Home Or Away", data={})
        return self.async_show_form(step_id="user", data_schema=vol.Schema({}))

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        return {SUBENTRY_PERSON: PersonFlow}


def _logged_in_user() -> str | None:
    """The HA user who is filling in the form."""
    if (request := current_request.get()) and (user := request.get("hass_user")):
        return user.id
    return None


class PersonFlow(ConfigSubentryFlow):
    """One person's setup: choose the HA user, then the rest is filled in."""

    _user_id: str
    _data: dict[str, Any]

    @property
    def _editing(self) -> str | None:
        if self.source == SOURCE_RECONFIGURE:
            return self._get_reconfigure_subentry().subentry_id
        return None

    def _others(self) -> list:
        return [
            subentry
            for subentry in self._get_entry().subentries.values()
            if subentry.subentry_id != self._editing
        ]

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        return await self._async_choose_user("user", user_input)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        return await self._async_choose_user("reconfigure", user_input)

    async def _async_choose_user(
        self, step_id: str, user_input: dict[str, Any] | None
    ) -> SubentryFlowResult:
        if user_input is not None:
            self._user_id = user_input[CONF_USER]
            return await self.async_step_settings()
        taken = {subentry.unique_id for subentry in self._others()}
        users = {u.id: u.name for u in await ha_users(self.hass) if u.id not in taken}
        if not users:
            return self.async_abort(reason="all_users_assigned")
        preferred = (
            self._get_reconfigure_subentry().unique_id
            if self._editing
            else _logged_in_user()
        )
        return self.async_show_form(
            step_id=step_id,
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_USER,
                        default=preferred if preferred in users else next(iter(users)),
                    ): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=[
                                selector.SelectOptionDict(value=uid, label=name)
                                for uid, name in users.items()
                            ],
                            mode=selector.SelectSelectorMode.DROPDOWN,
                        )
                    )
                }
            ),
        )

    async def async_step_settings(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            data = {**user_input, CONF_USER: self._user_id}
            errors = _errors(data)
            others = self._others()
            beacon = data[CONF_BEACON].lower()
            if any(o.data[CONF_BEACON].lower() == beacon for o in others):
                errors[CONF_BEACON] = "phone_in_use"
            name = data[CONF_NAME].casefold()
            if any(o.title.casefold() == name for o in others):
                errors[CONF_NAME] = "name_in_use"
            if not errors:
                self._data = data
                return await self.async_step_check()

        current = user_input
        if current is None:
            saved = self._get_reconfigure_subentry() if self._editing else None
            if saved and saved.unique_id in (self._user_id, None):
                current = {**DEFAULTS, **saved.data}
            else:
                current = await suggestions(
                    self.hass,
                    await phone_for_user(self.hass, self._user_id),
                    self._user_id,
                    self._others(),
                )
        networks = await recent_networks(self.hass, current.get(CONF_WIFI))
        return self.async_show_form(
            step_id="settings",
            data_schema=self.add_suggested_values_to_schema(
                _schema(self.hass, networks, current.get(CONF_BEACON)), current
            ),
            errors=errors,
        )

    async def async_step_check(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Show what is active. Submitting saves, whatever the result."""
        if user_input is None:
            return self.async_show_form(
                step_id="check",
                data_schema=vol.Schema({}),
                description_placeholders={"report": report(self.hass, self._data)},
            )
        title = self._data[CONF_NAME]
        if self._editing:
            return self.async_update_and_abort(
                self._get_entry(),
                self._get_reconfigure_subentry(),
                title=title,
                unique_id=self._user_id,
                data=self._data,
            )
        return self.async_create_entry(
            title=title, data=self._data, unique_id=self._user_id
        )
