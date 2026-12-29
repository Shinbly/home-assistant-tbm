"""Config flow: one entry for the API key, one subentry per followed stop."""

import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    SubentryFlowResult,
)
from homeassistant.const import CONF_API_KEY
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)
from homeassistant.util.location import distance

from .api import Stop, TbmAuthError, TbmClient, TbmError
from .const import (
    CONF_DIRECTIONS,
    CONF_STOP_REF,
    DOMAIN,
    PUBLIC_API_KEY,
    SUBENTRY_TYPE_STOP,
    TRAM_LINES,
)

_LOGGER = logging.getLogger(__name__)


def _client(hass: HomeAssistant, api_key: str) -> TbmClient:
    return TbmClient(async_get_clientsession(hass), api_key)


class TbmConfigFlow(ConfigFlow, domain=DOMAIN):
    """Ask for the API key."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Create the entry."""
        errors: dict[str, str] = {}
        if user_input is not None and not (errors := await self._check(user_input)):
            return self.async_create_entry(title="TBM", data=user_input)
        return self._form("user", PUBLIC_API_KEY, errors)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the API key."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None and not (errors := await self._check(user_input)):
            # The update listener reloads the entry.
            self.hass.config_entries.async_update_entry(entry, data=user_input)
            return self.async_abort(reason="reconfigure_successful")
        return self._form("reconfigure", entry.data[CONF_API_KEY], errors)

    async def _check(self, user_input: dict[str, Any]) -> dict[str, str]:
        try:
            await _client(self.hass, user_input[CONF_API_KEY]).async_get_directions()
        except TbmAuthError:
            return {"base": "invalid_auth"}
        except TbmError as err:
            _LOGGER.warning("TBM API error: %s", err)
            return {"base": "cannot_connect"}
        return {}

    def _form(self, step: str, key: str, errors: dict[str, str]) -> ConfigFlowResult:
        schema = vol.Schema({vol.Required(CONF_API_KEY, default=key): str})
        return self.async_show_form(step_id=step, data_schema=schema, errors=errors)

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        """Return the subentries of the integration."""
        return {SUBENTRY_TYPE_STOP: StopSubentryFlow}


class StopSubentryFlow(ConfigSubentryFlow):
    """Pick a stop, then the directions to follow."""

    _stops: dict[str, Stop]
    _names: dict[tuple[str, str], str]
    _stop: Stop

    async def _load(self) -> bool:
        client = _client(self.hass, self._get_entry().data[CONF_API_KEY])
        try:
            self._stops = {stop.ref: stop for stop in await client.async_get_stops()}
            self._names = await client.async_get_directions()
        except TbmError as err:
            _LOGGER.warning("TBM API error: %s", err)
            return False
        return bool(self._stops)

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Pick the stop."""
        if user_input is not None:
            self._stop = self._stops[user_input[CONF_STOP_REF]]
            return await self.async_step_directions()

        if not await self._load():
            return self.async_abort(reason="cannot_connect")
        followed = {item.unique_id for item in self._get_entry().subentries.values()}
        stops = [stop for ref, stop in self._stops.items() if ref not in followed]
        if not stops:
            return self.async_abort(reason="no_stops")
        home = self.hass.config
        nearest = min(
            stops,
            key=lambda stop: (
                distance(home.latitude, home.longitude, stop.latitude, stop.longitude)
                or 0
            ),
        )
        options = [
            SelectOptionDict(value=stop.ref, label=_stop_label(stop))
            for stop in sorted(stops, key=lambda stop: stop.name.casefold())
        ]
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_STOP_REF, default=nearest.ref): SelectSelector(
                        SelectSelectorConfig(
                            options=options, mode=SelectSelectorMode.DROPDOWN
                        )
                    )
                }
            ),
        )

    async def async_step_directions(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Pick the directions of a new stop."""
        errors: dict[str, str] = {}
        if user_input is not None:
            if directions := self._selected(user_input):
                return self.async_create_entry(
                    title=self._stop.name,
                    data={
                        CONF_STOP_REF: self._stop.ref,
                        CONF_DIRECTIONS: directions,
                    },
                    unique_id=self._stop.ref,
                )
            errors["base"] = "no_direction"
        return self._directions_form("directions", list(self._available()), errors)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Change the directions of a followed stop."""
        subentry = self._get_reconfigure_subentry()
        errors: dict[str, str] = {}
        if user_input is not None:
            if directions := self._selected(user_input):
                return self.async_update_and_abort(
                    self._get_entry(),
                    subentry,
                    data_updates={CONF_DIRECTIONS: directions},
                )
            errors["base"] = "no_direction"
        else:
            if not await self._load():
                return self.async_abort(reason="cannot_connect")
            if (stop := self._stops.get(subentry.data[CONF_STOP_REF])) is None:
                return self.async_abort(reason="unknown_stop")
            self._stop = stop
        available = self._available()
        current = [
            key
            for item in subentry.data[CONF_DIRECTIONS]
            if (key := f"{item['line_id']}_{item['direction']}") in available
        ]
        return self._directions_form("reconfigure", current, errors)

    def _available(self) -> dict[str, dict[str, str]]:
        """Directions of the lines that call at the stop."""
        return {
            f"{line_id}_{direction}": {
                "line_id": line_id,
                "direction": direction,
                "name": name,
            }
            for (line_id, direction), name in sorted(
                self._names.items(), key=lambda item: (TRAM_LINES[item[0][0]], item[0])
            )
            if line_id in self._stop.line_ids
        }

    def _selected(self, user_input: dict[str, Any]) -> list[dict[str, str]]:
        chosen = user_input[CONF_DIRECTIONS]
        return [item for key, item in self._available().items() if key in chosen]

    def _directions_form(
        self, step: str, default: list[str], errors: dict[str, str]
    ) -> SubentryFlowResult:
        options = [
            SelectOptionDict(
                value=key, label=f"{TRAM_LINES[item['line_id']]} → {item['name']}"
            )
            for key, item in self._available().items()
        ]
        return self.async_show_form(
            step_id=step,
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_DIRECTIONS, default=default): SelectSelector(
                        SelectSelectorConfig(
                            options=options,
                            multiple=True,
                            mode=SelectSelectorMode.LIST,
                        )
                    )
                }
            ),
            description_placeholders={"stop": self._stop.name},
            errors=errors,
        )


def _stop_label(stop: Stop) -> str:
    """Quinconces (B, C, D): some stops of different lines share their name."""
    letters = sorted(TRAM_LINES[line].removeprefix("Tram ") for line in stop.line_ids)
    return f"{stop.name} ({', '.join(letters)})"
