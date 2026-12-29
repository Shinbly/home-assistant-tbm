"""Trams of Bordeaux (TBM) for Home Assistant."""

import asyncio

from homeassistant.const import CONF_API_KEY, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import TbmClient
from .const import SUBENTRY_TYPE_STOP
from .coordinator import TbmConfigEntry, TbmStopCoordinator

PLATFORMS = [Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: TbmConfigEntry) -> bool:
    """Set up one coordinator per followed stop."""
    client = TbmClient(async_get_clientsession(hass), entry.data[CONF_API_KEY])
    coordinators = {
        subentry_id: TbmStopCoordinator(hass, entry, subentry, client)
        for subentry_id, subentry in entry.subentries.items()
        if subentry.subentry_type == SUBENTRY_TYPE_STOP
    }
    # Not async_config_entry_first_refresh: a stop that fails must not take the
    # others down, its sensors are unavailable until it answers.
    await asyncio.gather(*(item.async_refresh() for item in coordinators.values()))
    entry.runtime_data = coordinators

    entry.async_on_unload(entry.add_update_listener(_async_reload))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: TbmConfigEntry) -> bool:
    """Unload the entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def _async_reload(hass: HomeAssistant, entry: TbmConfigEntry) -> None:
    """Apply a stop that was added, changed or removed."""
    await hass.config_entries.async_reload(entry.entry_id)
