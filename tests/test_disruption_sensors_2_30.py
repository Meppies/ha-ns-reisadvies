"""Disruption times, planned works, replacement transport and my trip (v2.30.0)."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import aiohttp
from homeassistant.core import HomeAssistant, callback

from custom_components.ns_reisadvies import binary_sensor as bs_platform
from custom_components.ns_reisadvies._disruptions import (
    _extra_minutes,
    affects_trip,
    disruption_change_events,
    disruption_facts,
    disruption_snapshot,
    parse_disruptions,
    parse_time,
    upcoming,
)
from custom_components.ns_reisadvies.const import DOMAIN
from custom_components.ns_reisadvies.coordinator import NSUpdateCoordinator
from custom_components.ns_reisadvies.event import EVENT_TYPES
from custom_components.ns_reisadvies.sensor import (
    NATIONAL_DISRUPTION_SENSORS,
    ROUTE_DISRUPTION_SENSORS,
    NSNationalCountSensor,
    NSRouteDisruptionDetailSensor,
)

NOW = datetime(2026, 11, 30, 8, 0, tzinfo=UTC)


def _at(minutes: int) -> str:
    return (NOW + timedelta(minutes=minutes)).isoformat()


def _section(*codes: tuple[str, str]) -> list[dict[str, Any]]:
    return [{"section": {"stations": [
        {"uicCode": uic, "stationCode": code, "name": code,
         "coordinate": {"lat": 52.0, "lng": 5.0}}
        for uic, code in codes
    ]}}]


WEESP_HILVERSUM = _section(("8400678", "WP"), ("8400460", "NDB"), ("8400320", "HVS"))
ZWOLLE_EMMEN = _section(("8400747", "ZL"), ("8400208", "EMN"))


def _raw(
    disruption_id: str, kind: str = "DISRUPTION", *, active: bool = True,
    start: int = -30, end: int | None = 120, sections: Any = WEESP_HILVERSUM,
    **span: Any,
) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "id": disruption_id, "type": kind, "isActive": active,
        "title": f"{kind} {disruption_id}",
        "start": _at(start), "end": _at(end) if end is not None else None,
        "timespans": [{"situation": {"label": f"situation {disruption_id}"}, **span}],
        "publicationSections": sections,
    }
    return entry


TRIP = {
    "legs": [{
        "origin": {"name": "Weesp", "uicCode": "8400678"},
        "destination": {"name": "Hilversum", "uicCode": "8400320"},
        "stops": [],
    }],
}


# --------------------------------------------------------------------
# parsing
# --------------------------------------------------------------------


def test_extra_minutes_prefers_numbers_and_reads_labels() -> None:
    assert _extra_minutes({"minimumDurationInMinutes": 15, "maximumDurationInMinutes": 30}) == 30
    assert _extra_minutes({"minimumDurationInMinutes": 15}) == 15
    assert _extra_minutes({"shortLabel": "+15 min"}) == 15
    assert _extra_minutes({"label": "30-60 minuten extra reistijd"}) == 60
    assert _extra_minutes({"label": "Meer dan 1 uur extra"}) == 60
    assert _extra_minutes({"label": "More than 2 hours"}) == 120
    assert _extra_minutes({"label": "extra reistijd"}) is None
    assert _extra_minutes({"maximumDurationInMinutes": True, "label": ""}) is None
    assert _extra_minutes(None) is None


def test_parse_time_accepts_ns_offsets_and_rejects_rubbish() -> None:
    assert parse_time("2026-11-30T09:00:00+0100") == datetime(2026, 11, 30, 8, 0, tzinfo=UTC)
    assert parse_time("2026-11-30T08:00:00") == NOW
    assert parse_time("not a time") is None
    assert parse_time("") is None
    assert parse_time(None) is None


def test_parse_keeps_activity_phase_and_expected_end() -> None:
    raw = _raw("1", additionalTravelTime={"shortLabel": "+15 min"})
    raw["phase"] = {"id": "2", "label": "Impact bekend"}
    raw["expectedDuration"] = {"description": "Tot 10:00", "endTime": _at(120)}
    planned = _raw("2", "MAINTENANCE", active=False)
    planned["expectedDuration"] = "rubbish"
    first, second = parse_disruptions([raw, planned])
    assert first["active"] is True and second["active"] is False
    assert first["phase"] == "Impact bekend" and first["phase_id"] == "2"
    assert first["expected_end"] == _at(120)
    assert first["extra_minutes"] == 15
    assert second["phase_id"] is None and second["expected_end"] is None


# --------------------------------------------------------------------
# what is still to come, and what touches my trip
# --------------------------------------------------------------------


def test_upcoming_keeps_planned_works_within_the_horizon() -> None:
    items = parse_disruptions([
        _raw("now", "MAINTENANCE", active=True),
        _raw("soon", "MAINTENANCE", active=False, start=60 * 24, end=60 * 48),
        _raw("far", "MAINTENANCE", active=False, start=60 * 24 * 30, end=60 * 24 * 31),
        _raw("past", "MAINTENANCE", active=False, start=-600, end=-60),
        _raw("open", "MAINTENANCE", active=False, start=120, end=None),
        {**_raw("nostart", "MAINTENANCE", active=False), "start": None},
        {"id": "c", "type": "CALAMITY", "isActive": False, "title": "c"},
    ])
    assert [item["id"] for item in upcoming(items, NOW)] == ["soon", "open"]


def test_affects_trip_needs_place_and_time() -> None:
    keys = {"8400678", "8400320"}
    dep, arr = NOW + timedelta(minutes=10), NOW + timedelta(minutes=40)
    (active,) = parse_disruptions([_raw("a")])
    (later,) = parse_disruptions([_raw("b", active=False, start=120, end=240)])
    (before,) = parse_disruptions([_raw("c", active=False, start=-300, end=-200)])
    (elsewhere,) = parse_disruptions([_raw("d", sections=ZWOLLE_EMMEN)])
    (calamity,) = parse_disruptions([{"id": "e", "type": "CALAMITY", "title": "x"}])
    assert affects_trip(active, keys, dep, arr)
    assert not affects_trip(later, keys, dep, arr)
    assert not affects_trip(before, keys, dep, arr)
    assert not affects_trip(elsewhere, keys, dep, arr)
    # A calamity has no stations: it has its own national sensor.
    assert not affects_trip(calamity, keys, dep, arr)
    assert not affects_trip(active, set(), dep, arr)
    # No times for the trip: only what is happening now counts.
    assert affects_trip(active, keys, None, None)
    assert not affects_trip(later, keys, None, None)


# --------------------------------------------------------------------
# the facts the entities read
# --------------------------------------------------------------------


def _facts(
    active: list[dict[str, Any]], planned: list[dict[str, Any]],
    trip: dict[str, Any] | None = TRIP,
) -> dict[str, Any]:
    return disruption_facts(
        parse_disruptions(active), parse_disruptions(planned), trip,
        NOW + timedelta(minutes=10), NOW + timedelta(minutes=40), NOW,
    )


def test_facts_without_anything_are_quiet() -> None:
    facts = _facts([], [])
    assert facts["disruption"] is None and facts["disruption_start"] is None
    assert facts["extra_minutes"] is None and facts["impact"] is None
    assert facts["works"] == [] and facts["next_works"] is None
    assert not facts["trip_affected"] and not facts["alternative_transport"]


def test_facts_for_a_disruption_now_and_works_ahead() -> None:
    now = _raw("now", additionalTravelTime={"maximumDurationInMinutes": 30})
    now["impact"] = {"value": 3}
    now["phase"] = {"id": "2", "label": "Impact bekend"}
    now["expectedDuration"] = {"endTime": _at(90)}
    works = _raw(
        "works", "MAINTENANCE", active=False, start=60 * 24, end=60 * 48,
        alternativeTransport={"shortLabel": "stopbussen"}, period="Het hele weekend.",
    )
    facts = _facts([now], [works])
    assert facts["disruption_start"] == NOW - timedelta(minutes=30)
    assert facts["disruption_expected_end"] == NOW + timedelta(minutes=90)
    assert facts["extra_minutes"] == 30 and facts["impact"] == 3
    assert facts["phase"] == "Impact bekend" and facts["phase_id"] == "2"
    assert facts["next_works"]["id"] == "works"
    assert facts["next_works"]["start"] == NOW + timedelta(days=1)
    assert [item["id"] for item in facts["works_this_week"]] == ["works"]
    # Buses later, not now.
    assert facts["alternative_transport"] is False
    assert facts["alternative_transport_next"]["alternative_transport"] == "stopbussen"
    # The disruption now is on my stretch while I travel; the works are not.
    assert facts["trip_affected"] is True
    assert facts["trip_affected_by"]["id"] == "now"


def test_expected_end_falls_back_to_the_end_ns_gives() -> None:
    facts = _facts([_raw("now", end=200)], [])
    assert facts["disruption_expected_end"] == NOW + timedelta(minutes=200)


def test_works_next_week_are_not_this_week_and_buses_now_count() -> None:
    later = _raw("later", "MAINTENANCE", active=False, start=60 * 24 * 9, end=60 * 24 * 10)
    running = _raw(
        "running", "MAINTENANCE", start=-60, end=60,
        alternativeTransport={"shortLabel": "bussen"},
    )
    facts = _facts([running], [later])
    assert [item["id"] for item in facts["works"]] == ["running", "later"]
    assert [item["id"] for item in facts["works_this_week"]] == ["running"]
    assert facts["alternative_transport"] is True
    assert facts["alternative_transport_now"]["alternative_transport"] == "bussen"


def test_no_focus_trip_means_no_trip_affected() -> None:
    assert _facts([_raw("now")], [], trip=None)["trip_affected"] is False


# --------------------------------------------------------------------
# what changed
# --------------------------------------------------------------------


def _changes(previous_raw: tuple[list, list] | None, current_raw: tuple[list, list]):
    def snap(raw: tuple[list, list]):
        active, planned = parse_disruptions(raw[0]), parse_disruptions(raw[1])
        facts = disruption_facts(
            active, planned, TRIP, NOW + timedelta(minutes=10), NOW + timedelta(minutes=40), NOW,
        )
        return active, planned, facts, disruption_snapshot(active, planned, facts)

    previous = snap(previous_raw)[3] if previous_raw is not None else None
    active, planned, facts, current = snap(current_raw)
    return disruption_change_events(previous, current, active, planned, facts)


def test_first_look_is_not_news() -> None:
    assert _changes(None, ([_raw("now")], [])) == []


def test_updated_expected_end_and_phase_fire() -> None:
    before = _raw("now", sections=ZWOLLE_EMMEN)
    before["expectedDuration"] = {"endTime": _at(60)}
    after = _raw("now", sections=ZWOLLE_EMMEN)
    after["expectedDuration"] = {"endTime": _at(120)}
    after["phase"] = {"id": "3", "label": "Hersteld"}
    events = _changes(([before], []), ([after], []))
    assert [kind for kind, _ in events] == ["disruption_updated"]
    data = events[0][1]
    assert data["expected_end"] == _at(120) and data["previous_expected_end"] == _at(60)
    assert data["phase"] == "Hersteld" and data["previous_phase"] is None


def test_new_planned_works_are_announced_once() -> None:
    works = _raw("w", "MAINTENANCE", active=False, start=60 * 24, end=60 * 48, sections=ZWOLLE_EMMEN)
    events = _changes(([], []), ([], [works]))
    assert [kind for kind, _ in events] == ["works_announced"]
    assert events[0][1]["start"] == (NOW + timedelta(days=1)).isoformat()
    # Seen before: quiet.
    assert _changes(([], [works]), ([], [works])) == []


def test_trip_becoming_affected_fires_once() -> None:
    hit = _raw("hit", advices=["Reis via Utrecht."])
    events = _changes(([], []), ([hit], []))
    assert [kind for kind, _ in events] == ["trip_affected"]
    assert events[0][1]["advices"] == ["Reis via Utrecht."]
    assert _changes(([hit], []), ([hit], [])) == []


def test_the_event_entity_knows_the_new_kinds() -> None:
    assert {"disruption_updated", "works_announced", "trip_affected"} <= set(EVENT_TYPES)


# --------------------------------------------------------------------
# the coordinator: the planned feed and the facts on refresh
# --------------------------------------------------------------------


def _resp(status: int, payload: Any = None) -> MagicMock:
    response = MagicMock()
    response.status = status
    response.json = AsyncMock(return_value=payload if payload is not None else [])
    response.__aenter__ = AsyncMock(return_value=response)
    response.__aexit__ = AsyncMock(return_value=None)
    return response


def _coord(hass: HomeAssistant, **kw: Any) -> NSUpdateCoordinator:
    defaults = {"api_key": "k", "from_station": "Weesp", "to_station": "Hilversum"}
    defaults.update(kw)
    coord = NSUpdateCoordinator(hass, **defaults)
    coord._store = MagicMock()
    coord._store.async_save = AsyncMock()
    return coord


def _clear(hass: HomeAssistant) -> None:
    hass.data.setdefault(DOMAIN, {}).pop("shared_cache", None)


async def test_planned_feed_is_unfiltered_and_cached_for_an_hour(hass: HomeAssistant) -> None:
    _clear(hass)
    coord = _coord(hass)
    coord._session = MagicMock()
    coord._session.get = MagicMock(return_value=_resp(200, [_raw("w", "MAINTENANCE", active=False)]))
    items = await coord.async_fetch_planned_disruptions("nl")
    assert [item["id"] for item in items] == ["w"]
    assert "params" not in coord._session.get.call_args.kwargs
    await coord.async_fetch_planned_disruptions("nl")
    assert coord._session.get.call_count == 1


async def test_planned_feed_survives_trouble_and_needs_a_key(hass: HomeAssistant) -> None:
    _clear(hass)
    coord = _coord(hass)
    coord._session = MagicMock()
    coord._session.get = MagicMock(return_value=_resp(503))
    assert await coord.async_fetch_planned_disruptions() == []
    _clear(hass)
    coord._session.get = MagicMock(side_effect=aiohttp.ClientError("down"))
    assert await coord.async_fetch_planned_disruptions() == []
    assert await _coord(hass, api_key="").async_fetch_planned_disruptions() == []


async def test_refresh_fills_planned_works_and_fires_changes(hass: HomeAssistant) -> None:
    coord = _coord(hass)
    fired: list[str] = []

    @callback
    def listen(event: Any) -> None:
        fired.append(event.data["type"])

    hass.bus.async_listen(f"{DOMAIN}_event", listen)
    coord._focus_trip = TRIP
    coord.focus = {
        "departure": NOW + timedelta(minutes=10),
        "arrival": NOW + timedelta(minutes=40),
    }
    coord.route_disruptions = []
    coord.route_planned = []
    coord._refresh_route_disruptions(NOW)
    assert fired == []  # first look

    coord.route_disruptions = parse_disruptions([_raw("hit")])
    coord._refresh_route_disruptions(NOW)
    await hass.async_block_till_done()
    assert "disruption_started" in fired and "trip_affected" in fired
    assert coord.disruption_facts["trip_affected"] is True


async def test_update_reads_the_planned_feed_for_the_route(hass: HomeAssistant) -> None:
    coord = _coord(hass)
    soon = datetime.now(UTC) + timedelta(minutes=30)
    trips = [{
        "ctxRecon": "CTX-1",
        "legs": [{
            "origin": {"name": "Weesp", "uicCode": "8400678", "plannedDateTime": soon.isoformat()},
            "destination": {"name": "Hilversum", "uicCode": "8400320",
                            "plannedDateTime": (soon + timedelta(minutes=20)).isoformat()},
            "stops": [],
        }],
    }]
    tomorrow = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    later = (datetime.now(UTC) + timedelta(days=2)).isoformat()
    works = {**_raw("w", "MAINTENANCE", active=False), "start": tomorrow, "end": later}
    elsewhere = {**_raw("x", "MAINTENANCE", active=False, sections=ZWOLLE_EMMEN),
                 "start": tomorrow, "end": later}
    coord.async_fetch_disruptions = AsyncMock(return_value=[])
    coord.async_fetch_planned_disruptions = AsyncMock(
        return_value=parse_disruptions([works, elsewhere]),
    )
    coord._session = MagicMock()
    coord._session.get = MagicMock(return_value=_resp(200, {"trips": trips}))
    await coord._async_update_data()
    assert [item["id"] for item in coord.route_planned] == ["w"]
    assert coord.disruption_facts["next_works"]["id"] == "w"

    off = _coord(hass, disruptions=False)
    off.async_fetch_planned_disruptions = AsyncMock()
    off._session = MagicMock()
    off._session.get = MagicMock(return_value=_resp(200, {"trips": trips}))
    await off._async_update_data()
    assert off.route_planned == [] and off.planned_disruptions == []
    off.async_fetch_planned_disruptions.assert_not_awaited()


async def test_the_minute_tick_recounts_the_disruption_facts(hass: HomeAssistant) -> None:
    coord = _coord(hass)
    coord.data = []
    coord._refresh_route_disruptions = MagicMock()
    await coord.async_refresh_focus_live(NOW)
    coord._refresh_route_disruptions.assert_called_once_with(NOW)


# --------------------------------------------------------------------
# the entities
# --------------------------------------------------------------------


def _with_facts(hass: HomeAssistant, facts: dict[str, Any]) -> NSUpdateCoordinator:
    coord = _coord(hass)
    coord.disruption_facts = facts
    coord.focus = {"train": "IC 1537"}
    return coord


def _sensor(coord: NSUpdateCoordinator, key: str) -> NSRouteDisruptionDetailSensor:
    (description,) = [d for d in ROUTE_DISRUPTION_SENSORS if d.key == key]
    return NSRouteDisruptionDetailSensor(
        coord, description, route_unique_id="r", route_object_id="weesp_hilversum",
    )


def _binary(coord: NSUpdateCoordinator, key: str) -> bs_platform.NSFocusBinarySensor:
    (description,) = [d for d in bs_platform.FOCUS_BINARY_SENSORS if d.key == key]
    return bs_platform.NSFocusBinarySensor(
        coord, description, route_unique_id="r", route_object_id="weesp_hilversum",
    )


async def test_route_sensors_read_the_facts(hass: HomeAssistant) -> None:
    active = parse_disruptions([{
        **_raw("now", additionalTravelTime={"maximumDurationInMinutes": 30}, advices=["Neem de bus."]),
        "impact": {"value": 4}, "phase": {"id": "2", "label": "Impact bekend"},
    }])
    planned = parse_disruptions([_raw("w", "MAINTENANCE", active=False, start=60 * 24, end=60 * 48)])
    facts = disruption_facts(active, planned, TRIP, NOW, NOW + timedelta(minutes=30), NOW)
    coord = _with_facts(hass, facts)

    assert _sensor(coord, "extra_travel_minutes").native_value == 30
    assert _sensor(coord, "disruption_impact").native_value == 4
    phase = _sensor(coord, "disruption_phase")
    assert phase.native_value == "Impact bekend"
    assert phase.extra_state_attributes == {"phase_id": "2"}
    start = _sensor(coord, "disruption_start")
    assert start.native_value == NOW - timedelta(minutes=30)
    assert start.extra_state_attributes["advices"] == ["Neem de bus."]
    assert _sensor(coord, "disruption_expected_end").native_value == NOW + timedelta(minutes=120)
    works_start = _sensor(coord, "next_works_start")
    assert works_start.native_value == NOW + timedelta(days=1)
    assert works_start.extra_state_attributes["end"] == (NOW + timedelta(days=2)).isoformat()
    assert _sensor(coord, "next_works_end").native_value == NOW + timedelta(days=2)
    assert _sensor(coord, "unplanned_disruptions").extra_state_attributes is None


async def test_route_sensors_are_empty_without_facts(hass: HomeAssistant) -> None:
    coord = _with_facts(hass, {})
    for key in ("disruption_start", "next_works_start", "extra_travel_minutes"):
        sensor = _sensor(coord, key)
        assert sensor.native_value is None
        assert sensor.extra_state_attributes is None


async def test_binary_sensors_read_the_facts(hass: HomeAssistant) -> None:
    active = parse_disruptions([_raw(
        "now", "MAINTENANCE", advices=["Reis via Utrecht."],
        alternativeTransport={"shortLabel": "bussen"},
    )])
    planned = parse_disruptions([_raw(
        "w", "MAINTENANCE", active=False, start=60 * 24, end=60 * 48,
        alternativeTransport={"shortLabel": "stopbussen"},
    )])
    facts = disruption_facts(active, planned, TRIP, NOW, NOW + timedelta(minutes=30), NOW)
    coord = _with_facts(hass, facts)

    affected = _binary(coord, "trip_affected")
    assert affected.is_on is True
    assert affected.extra_state_attributes["advices"] == ["Reis via Utrecht."]
    assert affected.extra_state_attributes["train"] == "IC 1537"
    buses = _binary(coord, "alternative_transport")
    assert buses.is_on is True
    assert buses.extra_state_attributes["label"] == "bussen"
    assert buses.extra_state_attributes["next"]["alternative_transport"] == "stopbussen"
    week = _binary(coord, "works_this_week")
    assert week.is_on is True
    assert week.extra_state_attributes["count"] == 2

    coord.focus = {}
    assert _binary(coord, "trip_affected").is_on is None
    coord.disruption_facts = {}
    assert _binary(coord, "alternative_transport").extra_state_attributes == {
        "label": None, "title": None, "next": None,
    }
    assert _binary(coord, "works_this_week").extra_state_attributes == {
        "count": 0, "next_start": None, "works": [],
    }


async def test_national_counts_per_kind(hass: HomeAssistant) -> None:
    coord = _coord(hass)
    coord.disruptions = parse_disruptions([
        _raw("a"), _raw("b"), _raw("c", "MAINTENANCE"),
        {"id": "d", "type": "CALAMITY", "title": "x"},
    ])
    counts = {
        d.key: NSNationalCountSensor(coord, d, hub_id="hub")
        for d in NATIONAL_DISRUPTION_SENSORS
    }
    assert counts["national_unplanned_disruptions"].native_value == 2
    assert counts["national_engineering_works"].native_value == 1
    assert counts["national_calamities"].native_value == 1
    assert counts["national_calamities"].entity_id == "sensor.ns_calamities"
    assert counts["national_calamities"].unique_id == "hub_national_calamities"
