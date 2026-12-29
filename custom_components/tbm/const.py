"""Constants for the TBM integration."""

from datetime import timedelta

DOMAIN = "tbm"
SUBENTRY_TYPE_STOP = "stop"

CONF_STOP_REF = "stop_ref"
CONF_DIRECTIONS = "directions"

# Open data key published by Bordeaux Métropole, not a personal secret:
# https://transport.data.gouv.fr/datasets/offres-de-services-bus-tramway-gtfs
PUBLIC_API_KEY = "opendata-bordeaux-metropole-flux-gtfs-rt"

SCAN_INTERVAL = timedelta(seconds=30)
# The last known departures stay up this long when the API stops answering.
STALE_AFTER = timedelta(minutes=3)
MAX_DEPARTURES = 3

TRAM_LINES = {
    "59": "Tram A",
    "60": "Tram B",
    "61": "Tram C",
    "62": "Tram D",
    "163": "Tram E",
    "164": "Tram F",
}
