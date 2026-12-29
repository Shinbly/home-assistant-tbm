"""Shared fixtures: a fake TBM API answering like the real one."""

from datetime import timedelta

import pytest

from homeassistant.util import dt as dt_util

BASE = "https://bdx.mecatran.com/utw/ws/siri/2.0/bordeaux"
QUINCONCES = "bordeaux:StopPoint:BP:TQUIN_B:LOC"
LAURIERS = "bordeaux:StopPoint:BP:TLAURI:LOC"


@pytest.fixture(autouse=True)
def _custom_integrations(enable_custom_integrations):
    """Load custom_components/."""


@pytest.fixture(autouse=True)
def _no_retry_delay(monkeypatch):
    monkeypatch.setattr("custom_components.tbm.api.RETRY_DELAY", 0)


def stop_point(area, name, lat, lon, *lines):
    return {
        "StopPointRef": {"value": f"{area}-platform"},
        "StopAreaRef": {"value": area},
        "StopName": {"value": name, "lang": "fr"},
        "Lines": [{"value": f"bordeaux:Line:{line}:LOC"} for line in lines],
        "Location": {"latitude": lat, "longitude": lon},
    }


def line(line_id, *destinations):
    return {
        "LineRef": {"value": f"bordeaux:Line:{line_id}:LOC"},
        "Destinations": [
            {"PlaceName": [{"value": name}], "DirectionRef": {"value": str(index)}}
            for index, name in enumerate(destinations)
        ],
    }


def visit(line_id, direction, destination, scheduled, expected=None):
    """A tram, with its times in minutes from now."""

    def at(minutes):
        return (dt_util.utcnow() + timedelta(minutes=minutes)).isoformat()

    call = {"AimedDepartureTime": at(scheduled)}
    if expected is not None:
        call["ExpectedDepartureTime"] = at(expected)
    return {
        "MonitoredVehicleJourney": {
            "LineRef": {"value": f"bordeaux:Line:{line_id}:LOC"},
            "DirectionRef": {"value": direction},
            "DestinationName": [{"value": destination}],
            "MonitoredCall": call,
        }
    }


def monitoring(*visits):
    return {
        "Siri": {
            "ServiceDelivery": {
                "StopMonitoringDelivery": [{"MonitoredStopVisit": list(visits)}]
            }
        }
    }


def refusal(node, text):
    condition = {"UnapprovedKeyAccessError": {"ErrorText": text}}
    return {"Siri": {node: {"Status": True, "ErrorCondition": condition}}}


@pytest.fixture
def api(aioclient_mock):
    aioclient_mock.get(
        f"{BASE}/stoppoints-discovery.json",
        json={
            "Siri": {
                "StopPointsDelivery": {
                    "AnnotatedStopPointRef": [
                        stop_point(QUINCONCES, "Quinconces", 44.844, -0.573, "60"),
                        stop_point(QUINCONCES, "Quinconces", 44.845, -0.573, "61"),
                        stop_point(LAURIERS, "Lauriers", 44.879, -0.517, "59"),
                        stop_point("bus", "Epis", 44.873, -0.502, "66"),
                    ]
                }
            }
        },
    )
    aioclient_mock.get(
        f"{BASE}/lines-discovery.json",
        json={
            "Siri": {
                "LinesDelivery": {
                    "AnnotatedLineRef": [
                        line("59", "Le Haillan Rostand", "La Gardette"),
                        line("60", "Berges de la Garonne", "Pessac Centre"),
                        line("61", "Parc des Expositions", "Les Pyrénées"),
                        line("66", "Bus A", "Bus B"),
                    ]
                }
            }
        },
    )
    aioclient_mock.get(
        f"{BASE}/stop-monitoring.json",
        json=monitoring(
            visit("60", "1", "Cancelled", 1),
            visit("60", "1", "Pessac Centre", 4, 6),
            visit("60", "1", "France Alouette", 12, 12),
            visit("60", "1", "Pessac Centre", 20, 20),
            visit("60", "0", "Claveau", 3, 3),
        ),
    )
    return aioclient_mock
