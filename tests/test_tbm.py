"""Tests of the TBM integration, through Home Assistant."""

from datetime import datetime, timedelta

import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.tbm.const import DOMAIN, PUBLIC_API_KEY
from homeassistant.config_entries import ConfigSubentryData
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .conftest import BASE, LAURIERS, QUINCONCES, refusal

TO_PESSAC = {"line_id": "60", "direction": "1", "name": "Pessac Centre"}
TO_GARONNE = {"line_id": "60", "direction": "0", "name": "Berges de la Garonne"}
SENSOR = "sensor.quinconces_tram_b_to_pessac_centre"


@pytest.fixture
async def entry(hass, api):
    stop = ConfigSubentryData(
        data={"stop_ref": QUINCONCES, "directions": [TO_PESSAC, TO_GARONNE]},
        subentry_type="stop",
        title="Quinconces",
        unique_id=QUINCONCES,
    )
    entry = MockConfigEntry(
        domain=DOMAIN, data={"api_key": PUBLIC_API_KEY}, subentries_data=[stop]
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def start(hass):
    return await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})


async def test_add_integration_then_stop(hass, api):
    hass.config.latitude, hass.config.longitude = 44.845, -0.573
    form = await start(hass)
    done = await hass.config_entries.flow.async_configure(
        form["flow_id"], {"api_key": PUBLIC_API_KEY}
    )
    assert done["type"] == "create_entry"

    subentries = hass.config_entries.subentries
    form = await subentries.async_init(
        (done["result"].entry_id, "stop"), context={"source": "user"}
    )
    field = next(iter(form["data_schema"].schema))
    assert field.default() == QUINCONCES
    options = form["data_schema"].schema[field].config["options"]
    assert [item["label"] for item in options] == ["Lauriers (A)", "Quinconces (B, C)"]

    form = await subentries.async_configure(form["flow_id"], {"stop_ref": QUINCONCES})
    field = next(iter(form["data_schema"].schema))
    assert field.default() == ["60_0", "60_1", "61_0", "61_1"]
    form = await subentries.async_configure(form["flow_id"], {"directions": []})
    assert form["errors"] == {"base": "no_direction"}
    result = await subentries.async_configure(form["flow_id"], {"directions": ["60_1"]})
    assert result["type"] == "create_entry"
    await hass.async_block_till_done()
    assert hass.states.get(SENSOR)
    assert len(hass.states.async_entity_ids("sensor")) == 1

    # A followed stop is not offered twice.
    form = await subentries.async_init(
        (done["result"].entry_id, "stop"), context={"source": "user"}
    )
    field = next(iter(form["data_schema"].schema))
    options = form["data_schema"].schema[field].config["options"]
    assert [item["value"] for item in options] == [LAURIERS]


@pytest.mark.parametrize(
    ("answer", "error"),
    [
        ({"json": refusal("LinesDelivery", "Invalid access key: x")}, "invalid_auth"),
        ({"status": 503}, "cannot_connect"),
        ({"text": "<html>"}, "cannot_connect"),
        ({"json": {"Siri": {}}}, "cannot_connect"),
    ],
)
async def test_key_errors(hass, aioclient_mock, answer, error):
    aioclient_mock.get(f"{BASE}/lines-discovery.json", **answer)
    form = await start(hass)
    form = await hass.config_entries.flow.async_configure(
        form["flow_id"], {"api_key": "x"}
    )
    assert form["errors"] == {"base": error}


async def test_next_tram_skips_the_unconfirmed_one(hass, entry):
    state = hass.states.get(SENSOR)
    minutes = (datetime.fromisoformat(state.state) - dt_util.utcnow()).total_seconds()
    assert 5 < minutes / 60 <= 6
    assert state.attributes["destination"] == "Pessac Centre"
    assert state.attributes["delay"] == 2
    departures = state.attributes["departures"]
    assert [item["realtime"] for item in departures] == [False, True, True]
    assert departures[0]["delay"] is None


async def test_outage_keeps_the_last_departures_for_a_while(hass, entry, api, freezer):
    api.clear_requests()
    api.get(f"{BASE}/stop-monitoring.json", status=503)

    async def wait(**delta):
        freezer.tick(timedelta(**delta))
        async_fire_time_changed(hass)
        await hass.async_block_till_done(wait_background_tasks=True)

    await wait(seconds=31)
    assert api.call_count == 2  # one try and one retry
    assert hass.states.get(SENSOR).state != "unavailable"
    await wait(minutes=3)
    assert hass.states.get(SENSOR).state == "unavailable"


async def test_change_directions(hass, entry):
    subentry_id = next(iter(entry.subentries))
    form = await entry.start_subentry_reconfigure_flow(hass, subentry_id)
    field = next(iter(form["data_schema"].schema))
    assert field.default() == ["60_1", "60_0"]
    result = await hass.config_entries.subentries.async_configure(
        form["flow_id"], {"directions": ["60_1", "61_0"]}
    )
    assert result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    entities = er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    assert {item.unique_id for item in entities} == {
        f"{QUINCONCES}_60_1",
        f"{QUINCONCES}_61_0",
    }


async def test_change_key_and_unload(hass, entry):
    form = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        form["flow_id"], {"api_key": "mine"}
    )
    assert result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    assert entry.data == {"api_key": "mine"}
    assert await hass.config_entries.async_unload(entry.entry_id)
