"""Polls the departures of one stop."""

from datetime import datetime
import logging

from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import Departure, TbmClient, TbmError
from .const import CONF_STOP_REF, DOMAIN, SCAN_INTERVAL, STALE_AFTER

_LOGGER = logging.getLogger(__name__)

type TbmConfigEntry = ConfigEntry[dict[str, TbmStopCoordinator]]


class TbmStopCoordinator(DataUpdateCoordinator[list[Departure]]):
    """Departures of one stop."""

    config_entry: TbmConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: TbmConfigEntry,
        subentry: ConfigSubentry,
        client: TbmClient,
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {subentry.title}",
            update_interval=SCAN_INTERVAL,
        )
        self.subentry = subentry
        self._client = client
        self._updated_at: datetime | None = None

    async def _async_update_data(self) -> list[Departure]:
        try:
            departures = await self._client.async_get_departures(
                self.subentry.data[CONF_STOP_REF]
            )
        except TbmError as err:
            # A missed poll or two must not make the sensors unavailable.
            if self._updated_at and dt_util.utcnow() - self._updated_at < STALE_AFTER:
                _LOGGER.debug("Keeping the last departures: %s", err)
                return self.data
            raise UpdateFailed(f"TBM API error: {err}") from err
        self._updated_at = dt_util.utcnow()
        return departures
