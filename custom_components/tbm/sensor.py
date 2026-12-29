"""Next tram sensors, one per line and direction of each followed stop."""

from datetime import datetime
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .api import Departure
from .const import CONF_DIRECTIONS, CONF_STOP_REF, DOMAIN, MAX_DEPARTURES, TRAM_LINES
from .coordinator import TbmConfigEntry, TbmStopCoordinator

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TbmConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensors."""
    registry = er.async_get(hass)
    for subentry_id, coordinator in entry.runtime_data.items():
        sensors = [
            NextTramSensor(coordinator, direction)
            for direction in coordinator.subentry.data[CONF_DIRECTIONS]
        ]
        # Drop the sensors of the directions that are no longer followed.
        wanted = {sensor.unique_id for sensor in sensors}
        for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
            if (
                entity.config_subentry_id == subentry_id
                and entity.unique_id not in wanted
            ):
                registry.async_remove(entity.entity_id)
        async_add_entities(sensors, config_subentry_id=subentry_id)


class NextTramSensor(CoordinatorEntity[TbmStopCoordinator], SensorEntity):
    """Departure time of the next tram."""

    _attr_attribution = "Data provided by TBM / Bordeaux Métropole"
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_has_entity_name = True
    _attr_translation_key = "next_tram"
    _unrecorded_attributes = frozenset({"departures"})

    def __init__(
        self, coordinator: TbmStopCoordinator, direction: dict[str, str]
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator)
        self._line_id = direction["line_id"]
        self._direction = direction["direction"]
        self._line = TRAM_LINES[self._line_id]
        stop_ref = coordinator.subentry.data[CONF_STOP_REF]
        self._attr_unique_id = f"{stop_ref}_{self._line_id}_{self._direction}"
        self._attr_translation_placeholders = {
            "line": self._line,
            "destination": direction["name"],
        }
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, stop_ref)},
            name=coordinator.subentry.title,
            manufacturer="TBM",
            entry_type=DeviceEntryType.SERVICE,
        )

    def _upcoming(self) -> list[Departure]:
        now = dt_util.utcnow()
        return [
            item
            for item in self.coordinator.data or []
            if item.line_id == self._line_id
            and item.direction == self._direction
            and item.time > now
        ]

    @property
    def _next(self) -> Departure | None:
        """Next tram known to be running: the others may be cancelled."""
        return next((item for item in self._upcoming() if item.realtime), None)

    @property
    def native_value(self) -> datetime | None:
        """Departure time of the next tram."""
        return departure.time if (departure := self._next) else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Details of the next tram, and the ones after it."""
        departure = self._next
        return {
            "line": self._line,
            "destination": departure.destination if departure else None,
            "delay": _minutes(departure),
            "departures": [
                {
                    "time": item.time.isoformat(),
                    "scheduled": item.scheduled.isoformat(),
                    "destination": item.destination,
                    "realtime": item.realtime,
                    "delay": _minutes(item),
                }
                for item in self._upcoming()[:MAX_DEPARTURES]
            ],
        }


def _minutes(departure: Departure | None) -> int | None:
    if departure is None or departure.delay is None:
        return None
    return round(departure.delay.total_seconds() / 60)
