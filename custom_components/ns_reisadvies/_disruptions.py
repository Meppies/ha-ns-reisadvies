"""Pure parsing for NS's disruptions feed.

Kept free of Home Assistant imports, like ``_filter``, ``_departure``
and ``_live``, so the shapes NS returns can be tested on their own.

``/v3/disruptions`` answers with two different kinds of thing under
one roof:

* **DISRUPTION** and **MAINTENANCE** — a stretch of railway with a
  problem. These carry ``timespans`` (what is wrong, why, what to do
  instead) and ``publicationSections`` listing every station on the
  affected stretch, each with its coordinates. That is what lets the
  card draw where the trouble is.
* **CALAMITY** — an announcement rather than a stretch: a title, a
  description, a link, and no stations at all.

``parse_disruptions`` flattens both into one shape so nothing
downstream has to know which it is holding.
"""
from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from typing import Any

#: The three kinds NS publishes.
DISRUPTION_TYPES = ("DISRUPTION", "MAINTENANCE", "CALAMITY")

_TAGS = re.compile(r"<[^>]+>")
_NUMBER = re.compile(r"\d+")

#: How far ahead planned engineering works count as "this week".
WORKS_SOON_DAYS = 7


def disruption_language(tag: str | None) -> str:
    """Which of NS's two languages to ask these texts in.

    NS publishes them in Dutch and in English and in nothing else, and
    answers a reader it has no language for in Dutch. English is the
    one more readers share, so Dutch is what a Dutch reader gets and
    English is what everyone else gets, rather than leaving a German
    or French Home Assistant with Dutch.
    """
    code = str(tag or "").strip().lower().replace("_", "-").split("-")[0]
    return "nl" if code == "nl" else "en"


def _text(value: Any) -> str:
    """Strip the bit of HTML NS puts in calamity bodies."""
    if not isinstance(value, str):
        return ""
    return " ".join(_TAGS.sub(" ", value).split())


def _first(entries: Any) -> dict[str, Any]:
    if isinstance(entries, list):
        for entry in entries:
            if isinstance(entry, dict):
                return entry
    return {}


def _label(entry: Any, key: str = "label") -> str | None:
    if isinstance(entry, dict):
        value = entry.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _sections(entry: dict[str, Any]) -> list[list[dict[str, Any]]]:
    """The affected stretches, each as its own run of stations.

    NS publishes a disruption that hits two lines — "Zwolle - Emmen;
    Almelo - Hardenberg" — as two sections. Flattening them into one
    list makes the map draw a line from the end of one stretch to the
    start of the other, straight across country, so they are kept
    apart and drawn apart.
    """
    out: list[list[dict[str, Any]]] = []
    for section in entry.get("publicationSections") or []:
        if not isinstance(section, dict):
            continue
        inner = section.get("section")
        if not isinstance(inner, dict):
            continue
        run: list[dict[str, Any]] = []
        seen: set[str] = set()
        for station in inner.get("stations") or []:
            if not isinstance(station, dict):
                continue
            uic = str(station.get("uicCode") or "")
            code = str(station.get("stationCode") or "").upper()
            key = uic or code or str(station.get("name") or "")
            if not key or key in seen:
                continue
            seen.add(key)
            where = station.get("coordinate") or {}
            try:
                lat = float(where["lat"])
                lng = float(where["lng"])
            except (KeyError, TypeError, ValueError):
                lat = lng = None  # type: ignore[assignment]
            run.append({
                "name": str(station.get("name") or "").strip(),
                "uicCode": uic,
                "stationCode": code,
                "lat": lat,
                "lng": lng,
            })
        if run:
            out.append(run)
    return out


def _flatten(sections: list[list[dict[str, Any]]]) -> list[dict[str, Any]]:
    """One list of stations for matching a route and for attributes."""
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for run in sections:
        for station in run:
            key = station["uicCode"] or station["stationCode"] or station["name"]
            if key in seen:
                continue
            seen.add(key)
            out.append(station)
    return out


def _extra_minutes(block: Any) -> int | None:
    """NS's extra journey time as a number of minutes, the most it says.

    NS gives minutes as numbers where it has them and always gives a
    label ("+15 min", "30-60 minuten", "1 uur"); the label is the
    fallback, read for its largest number.
    """
    if not isinstance(block, dict):
        return None
    for key in ("maximumDurationInMinutes", "minimumDurationInMinutes"):
        value = block.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0:
            return int(value)
    label = _label(block, "shortLabel") or _label(block)
    if not label:
        return None
    numbers = [int(number) for number in _NUMBER.findall(label)]
    if not numbers:
        return None
    lowered = label.lower()
    hours = ("uur" in lowered or "hour" in lowered) and "min" not in lowered
    return max(numbers) * (60 if hours else 1)


def parse_time(value: Any) -> datetime | None:
    """An NS timestamp as an aware datetime, or None."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip())
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def parse_disruptions(payload: Any) -> list[dict[str, Any]]:
    """Flatten NS's answer into one shape per disruption."""
    if not isinstance(payload, list):
        return []

    out: list[dict[str, Any]] = []
    for entry in payload:
        if not isinstance(entry, dict):
            continue
        kind = str(entry.get("type") or "").upper()
        if kind not in DISRUPTION_TYPES:
            continue
        span = _first(entry.get("timespans"))
        sections = _sections(entry)
        stations = _flatten(sections)
        advices = [
            " ".join(str(line).split())
            for line in (span.get("advices") or [])
            if isinstance(line, str) and line.strip()
        ]
        body = " ".join(
            _text((item.get("content") or {}).get("text"))
            for item in entry.get("bodyItems") or []
            if isinstance(item, dict)
        ).strip()
        summary = (
            _label(span.get("situation"))
            or _text(entry.get("description"))
            or body
            or str(entry.get("title") or "").strip()
        )
        out.append({
            "id": str(entry.get("id") or ""),
            "type": kind,
            "title": str(entry.get("title") or "").strip(),
            "summary": summary,
            "cause": _label(span.get("cause")),
            "period": _label(span, "period"),
            "start": entry.get("start") or span.get("start"),
            "end": entry.get("end") or span.get("end"),
            "expected_until": _label(entry.get("expectedDuration"), "description"),
            "extra_travel_time": (
                _label(span.get("additionalTravelTime"), "shortLabel")
                or _label(span.get("additionalTravelTime"))
            ),
            "alternative_transport": (
                _label(span.get("alternativeTransport"), "shortLabel")
                or _label(span.get("alternativeTransport"))
            ),
            "extra_minutes": _extra_minutes(span.get("additionalTravelTime")),
            "impact": (entry.get("impact") or {}).get("value"),
            "phase": _label(entry.get("phase")),
            "phase_id": (
                str((entry.get("phase") or {}).get("id"))
                if isinstance(entry.get("phase"), dict) and (entry.get("phase") or {}).get("id") is not None
                else None
            ),
            # NS marks what is happening now; planned works ahead are
            # inactive until they start. Missing means active, as the
            # feed only ever leaves it out of calamities.
            "active": entry.get("isActive") is not False,
            "expected_end": (entry.get("expectedDuration") or {}).get("endTime")
            if isinstance(entry.get("expectedDuration"), dict) else None,
            "advices": advices,
            "url": entry.get("url") or None,
            "stations": stations,
            "sections": sections,
            # Both spellings, because a route is matched on whichever
            # the planner happens to carry.
            "station_keys": sorted(
                {s["uicCode"] for s in stations if s["uicCode"]}
                | {s["stationCode"] for s in stations if s["stationCode"]}
            ),
        })
    return out


def station_keys_of(trips: Any) -> set[str]:
    """Every station a route's planned journeys touch.

    Not just the two ends: a disruption between two stations halfway
    along the journey is exactly the one worth being told about.
    """
    keys: set[str] = set()
    for trip in trips or []:
        if not isinstance(trip, dict):
            continue
        for leg in trip.get("legs") or []:
            if not isinstance(leg, dict):
                continue
            places: list[Any] = [leg.get("origin"), leg.get("destination")]
            places.extend(leg.get("stops") or [])
            for place in places:
                if not isinstance(place, dict):
                    continue
                for field in ("uicCode", "stationCode", "code"):
                    value = place.get(field)
                    if value:
                        keys.add(str(value).upper())
    return keys


def affecting(
    disruptions: list[dict[str, Any]], keys: set[str],
) -> list[dict[str, Any]]:
    """The disruptions that touch any of these stations.

    A calamity has no stations of its own, so it is national news and
    never filtered out: NS publishes those exactly when everyone needs
    to know.
    """
    if not keys:
        return [d for d in disruptions if d.get("type") == "CALAMITY"]
    out: list[dict[str, Any]] = []
    for disruption in disruptions:
        if disruption.get("type") == "CALAMITY":
            out.append(disruption)
            continue
        if keys & {str(key).upper() for key in disruption.get("station_keys") or []}:
            out.append(disruption)
    return out


def of_types(
    disruptions: list[dict[str, Any]], types: list[str] | None,
) -> list[dict[str, Any]]:
    """Narrow to the kinds the card asked for."""
    if not types:
        return list(disruptions)
    wanted = {str(kind).upper() for kind in types}
    return [d for d in disruptions if d.get("type") in wanted]


def upcoming(
    disruptions: list[dict[str, Any]], now: datetime, days: int = 14,
) -> list[dict[str, Any]]:
    """Planned items that have not started yet and start within ``days``.

    NS lists planned engineering works well ahead, marked inactive
    until they begin; anything already running is in the active feed.
    """
    horizon = now + timedelta(days=days)
    out: list[dict[str, Any]] = []
    for item in disruptions:
        if item.get("active") or item.get("type") == "CALAMITY":
            continue
        start = parse_time(item.get("start"))
        end = parse_time(item.get("end"))
        if start is None or start > horizon:
            continue
        if end is not None and end <= now:
            continue
        out.append(item)
    return out


def _window(item: dict[str, Any]) -> tuple[datetime | None, datetime | None]:
    return parse_time(item.get("start")), parse_time(item.get("end"))


def _sort_key(item: dict[str, Any]) -> datetime:
    return parse_time(item.get("start")) or datetime.min.replace(tzinfo=UTC)


def _brief(item: dict[str, Any]) -> dict[str, Any]:
    """The part of a disruption a notification reads."""
    start, end = _window(item)
    return {
        "id": item.get("id"),
        "disruption_type": item.get("type"),
        "title": item.get("title"),
        "summary": item.get("summary"),
        "period": item.get("period"),
        "start": start,
        "end": end,
        "alternative_transport": item.get("alternative_transport"),
        "extra_travel_time": item.get("extra_travel_time"),
        "advices": item.get("advices") or [],
    }


def affects_trip(
    item: dict[str, Any], trip_keys: set[str],
    departure: datetime | None, arrival: datetime | None,
) -> bool:
    """Whether a disruption lies on this trip's stations while it runs.

    A calamity has no stations, so it cannot be placed on a trip; NS
    also uses it for regional notices. It has its own national sensor
    (``binary_sensor.ns_calamity``) rather than switching every trip on.
    Without times for the trip, only what is happening now counts.
    """
    if item.get("type") == "CALAMITY":
        return False
    keys = {str(key).upper() for key in item.get("station_keys") or []}
    if not trip_keys or not keys & trip_keys:
        return False
    start, end = _window(item)
    if departure is None or arrival is None:
        return bool(item.get("active"))
    if start is not None and start > arrival:
        return False
    return not (end is not None and end < departure)


def disruption_facts(
    active: list[dict[str, Any]],
    planned: list[dict[str, Any]],
    trip: dict[str, Any] | None,
    departure: datetime | None,
    arrival: datetime | None,
    now: datetime,
) -> dict[str, Any]:
    """Everything the route's disruption entities read, in one place.

    ``active`` and ``planned`` are already narrowed to the route.
    """
    current = sorted(
        (item for item in active if item.get("type") != "CALAMITY"), key=_sort_key,
    )
    first = current[0] if current else None

    works = sorted(
        (item for item in [*active, *planned] if item.get("type") == "MAINTENANCE"),
        key=_sort_key,
    )
    works = [item for item in works if (_window(item)[1] or now) >= now]
    soon = now + timedelta(days=WORKS_SOON_DAYS)
    this_week = [item for item in works if (_window(item)[0] or now) <= soon]

    minutes = [item["extra_minutes"] for item in current if item.get("extra_minutes")]
    impacts = [
        int(item["impact"]) for item in active
        if isinstance(item.get("impact"), (int, float)) and not isinstance(item.get("impact"), bool)
    ]
    buses_now = [item for item in active if item.get("alternative_transport")]
    buses_later = sorted(
        (item for item in planned if item.get("alternative_transport")), key=_sort_key,
    )

    trip_keys = station_keys_of([trip]) if trip else set()
    hits = [
        item for item in [*active, *planned]
        if trip and affects_trip(item, trip_keys, departure, arrival)
    ]
    hits.sort(key=lambda item: (not item.get("active"), _sort_key(item)))

    return {
        "disruption_start": _window(first)[0] if first else None,
        "disruption_expected_end": (
            parse_time(first.get("expected_end")) or _window(first)[1] if first else None
        ),
        "disruption": _brief(first) if first else None,
        "extra_minutes": max(minutes) if minutes else None,
        "impact": max(impacts) if impacts else None,
        "phase": first.get("phase") if first else None,
        "phase_id": first.get("phase_id") if first else None,
        "alternative_transport": bool(buses_now),
        "alternative_transport_now": _brief(buses_now[0]) if buses_now else None,
        "alternative_transport_next": _brief(buses_later[0]) if buses_later else None,
        "works": [_brief(item) for item in works],
        "next_works": _brief(works[0]) if works else None,
        "works_this_week": [_brief(item) for item in this_week],
        "trip_affected": bool(hits),
        "trip_affected_by": _brief(hits[0]) if hits else None,
    }


def disruption_snapshot(
    active: list[dict[str, Any]], planned: list[dict[str, Any]], facts: dict[str, Any],
) -> dict[str, Any]:
    """What the next look compares against to tell what changed."""
    return {
        "active": {
            str(item["id"]): (item.get("expected_end") or item.get("end"), item.get("phase"))
            for item in active if item.get("id")
        },
        "planned": {str(item["id"]) for item in planned if item.get("id")},
        "trip_affected_by": (facts.get("trip_affected_by") or {}).get("id"),
    }


def disruption_change_events(
    previous: dict[str, Any] | None,
    current: dict[str, Any],
    active: list[dict[str, Any]],
    planned: list[dict[str, Any]],
    facts: dict[str, Any],
) -> list[tuple[str, dict[str, Any]]]:
    """Updates, newly announced works and a trip that became affected.

    Nothing fires on the first look (``previous`` is None), the same
    rule as for started and ended disruptions.
    """
    if previous is None:
        return []
    out: list[tuple[str, dict[str, Any]]] = []
    by_id = {str(item.get("id")): item for item in [*active, *planned] if item.get("id")}
    for disruption_id, (until, phase) in current["active"].items():
        before = previous["active"].get(disruption_id)
        if before is not None and before != (until, phase):
            item = by_id.get(disruption_id, {})
            out.append(("disruption_updated", {
                "id": disruption_id,
                "disruption_type": item.get("type"),
                "title": item.get("title"),
                "expected_end": until,
                "phase": phase,
                "previous_expected_end": before[0],
                "previous_phase": before[1],
            }))
    known = set(previous["planned"]) | set(previous["active"])
    for disruption_id in sorted(current["planned"] - known):
        brief = _brief(by_id.get(disruption_id, {"id": disruption_id}))
        out.append(("works_announced", {
            **brief,
            "start": brief["start"].isoformat() if brief["start"] else None,
            "end": brief["end"].isoformat() if brief["end"] else None,
        }))
    hit = current.get("trip_affected_by")
    if hit and not previous.get("trip_affected_by"):
        brief = facts.get("trip_affected_by") or {}
        out.append(("trip_affected", {
            "id": hit,
            "disruption_type": brief.get("disruption_type"),
            "title": brief.get("title"),
            "summary": brief.get("summary"),
            "advices": brief.get("advices") or [],
            "extra_travel_time": brief.get("extra_travel_time"),
        }))
    return out
