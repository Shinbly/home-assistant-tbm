"""Client for TBM's SIRI Lite API (Bordeaux Métropole open data)."""

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

import aiohttp

from .const import TRAM_LINES

BASE_URL = "https://bdx.mecatran.com/utw/ws/siri/2.0/bordeaux"
TIMEOUT = aiohttp.ClientTimeout(total=15)
RETRY_DELAY = 2


class TbmError(Exception):
    """The API gave no usable answer. An empty answer is not an error."""


class TbmTransientError(TbmError):
    """Asking again right away has a chance to work."""


class TbmAuthError(TbmError):
    """The access key is refused."""


@dataclass(frozen=True, slots=True)
class Departure:
    """A tram announced at a stop."""

    line_id: str
    direction: str
    destination: str
    scheduled: datetime
    expected: datetime | None

    @property
    def realtime(self) -> bool:
        """Cancelled trams stay in the answer with their scheduled time only."""
        return self.expected is not None

    @property
    def time(self) -> datetime:
        """Best known departure time."""
        return self.expected or self.scheduled

    @property
    def delay(self) -> timedelta | None:
        """Gap with the timetable, negative when early."""
        return self.expected - self.scheduled if self.expected else None


@dataclass(slots=True)
class Stop:
    """A tram stop, covering all its platforms."""

    ref: str
    name: str
    latitude: float
    longitude: float
    line_ids: set[str] = field(default_factory=set)


class TbmClient:
    """Read-only access to the API."""

    def __init__(self, session: aiohttp.ClientSession, api_key: str) -> None:
        """Initialize the client."""
        self._session = session
        self._api_key = api_key

    async def async_get_stops(self) -> list[Stop]:
        """Return every tram stop of the network."""
        siri = await self._get("stoppoints-discovery")
        delivery = _delivery(siri, "StopPointsDelivery")
        stops: dict[str, Stop] = {}
        for node in _dicts(delivery.get("AnnotatedStopPointRef")):
            ref = _text(node.get("StopAreaRef")) or _text(node.get("StopPointRef"))
            name = _text(node.get("StopName"))
            location = node.get("Location") or {}
            lat, lon = location.get("latitude"), location.get("longitude")
            lines = {_line_id(line) for line in _dicts(node.get("Lines"))}
            lines &= TRAM_LINES.keys()
            if not (ref and name and lines) or lat is None or lon is None:
                continue
            stops.setdefault(ref, Stop(ref, name, lat, lon)).line_ids.update(lines)
        return list(stops.values())

    async def async_get_directions(self) -> dict[tuple[str, str], str]:
        """Return the destinations of the trams, by (line id, direction)."""
        siri = await self._get("lines-discovery")
        delivery = _delivery(siri, "LinesDelivery")
        directions: dict[tuple[str, str], str] = {}
        for node in _dicts(delivery.get("AnnotatedLineRef")):
            line_id = _line_id(node.get("LineRef"))
            if line_id not in TRAM_LINES:
                continue
            for item in _dicts(node.get("Destinations")):
                direction = _text(item.get("DirectionRef"))
                name = _text(item.get("PlaceName"))
                if direction and name:
                    directions[line_id, direction] = name
        return directions

    async def async_get_departures(self, stop_ref: str) -> list[Departure]:
        """Return the trams of the next hour, soonest first."""
        siri = await self._get(
            "stop-monitoring", MonitoringRef=stop_ref, PreviewInterval="PT60M"
        )
        service = _delivery(siri, "ServiceDelivery")
        deliveries = _dicts(service.get("StopMonitoringDelivery"))
        if not deliveries:
            raise TbmError("no StopMonitoringDelivery in the answer")
        departures: dict[tuple[str, str, datetime], Departure] = {}
        for delivery in deliveries:
            _raise_on_error(delivery)
            for visit in _dicts(delivery.get("MonitoredStopVisit")):
                if departure := _parse_visit(visit):
                    key = (departure.line_id, departure.direction, departure.scheduled)
                    departures.setdefault(key, departure)
        return sorted(departures.values(), key=lambda item: item.time)

    async def _get(self, endpoint: str, **params: str) -> dict[str, Any]:
        """Return the Siri node, retrying once on transient errors."""
        try:
            return await self._get_once(endpoint, params)
        except TbmTransientError:
            await asyncio.sleep(RETRY_DELAY)
            return await self._get_once(endpoint, params)

    async def _get_once(self, endpoint: str, params: dict[str, str]) -> dict[str, Any]:
        try:
            async with self._session.get(
                f"{BASE_URL}/{endpoint}.json",
                params={"AccountKey": self._api_key, **params},
                timeout=TIMEOUT,
            ) as response:
                if response.status >= 500:
                    raise TbmTransientError(f"HTTP {response.status}")
                if response.status != 200:
                    raise TbmError(f"HTTP {response.status}")
                data = await response.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            # Only the type: the message may embed the URL, hence the key.
            raise TbmTransientError(type(err).__name__) from None
        siri = data.get("Siri") if isinstance(data, dict) else None
        if not isinstance(siri, dict):
            raise TbmError("no Siri node in the answer")
        return siri


def _delivery(siri: dict[str, Any], key: str) -> dict[str, Any]:
    delivery = siri.get(key)
    if not isinstance(delivery, dict):
        raise TbmError(f"no {key} in the answer")
    _raise_on_error(delivery)
    return delivery


def _raise_on_error(node: dict[str, Any]) -> None:
    """Refusals come as HTTP 200, with the reason in ErrorCondition."""
    condition = node.get("ErrorCondition")
    if not isinstance(condition, dict) or not condition:
        return
    texts = [
        error["ErrorText"]
        for error in condition.values()
        if isinstance(error, dict) and isinstance(error.get("ErrorText"), str)
    ]
    message = ", ".join(texts or condition)
    # An unknown stop is reported as UnapprovedKeyAccessError too, so only the
    # text tells a refused key.
    if "access key" in message.lower():
        raise TbmAuthError("access key refused")
    raise TbmError(message)


def _parse_visit(visit: dict[str, Any]) -> Departure | None:
    journey = visit.get("MonitoredVehicleJourney")
    if not isinstance(journey, dict):
        return None
    call = journey.get("MonitoredCall")
    line_id = _line_id(journey.get("LineRef"))
    direction = _text(journey.get("DirectionRef"))
    if not isinstance(call, dict) or line_id not in TRAM_LINES or not direction:
        return None
    expected = _date(call.get("ExpectedDepartureTime")) or _date(
        call.get("ExpectedArrivalTime")
    )
    # Trams added during a disruption may have no scheduled time.
    scheduled = (
        _date(call.get("AimedDepartureTime"))
        or _date(call.get("AimedArrivalTime"))
        or expected
    )
    if scheduled is None:
        return None
    destination = _text(journey.get("DestinationName")) or _text(
        journey.get("DirectionName")
    )
    return Departure(line_id, direction, destination or "", scheduled, expected)


def _dicts(node: Any) -> list[dict[str, Any]]:
    nodes = node if isinstance(node, list) else [node]
    return [item for item in nodes if isinstance(item, dict)]


def _text(node: Any) -> str | None:
    """Read a SIRI text: bare, wrapped in {value: ...}, or in a list."""
    if isinstance(node, str):
        return node.strip() or None
    if isinstance(node, dict):
        return _text(node.get("value"))
    if isinstance(node, list):
        return next((text for item in node if (text := _text(item))), None)
    return None


def _line_id(node: Any) -> str:
    """bordeaux:Line:60:LOC -> 60."""
    text = _text(node) or ""
    return text.removeprefix("bordeaux:Line:").removesuffix(":LOC")


def _date(node: Any) -> datetime | None:
    if not isinstance(node, str):
        return None
    try:
        date = datetime.fromisoformat(node)
    except ValueError:
        return None
    return date if date.tzinfo else None
