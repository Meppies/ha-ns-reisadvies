"""Trips saved from the search card, per user, kept until arrival (v2.32.0).

A search answers a question and forgets it; a saved trip is the one the
traveller picked, so it has to be there again on the phone during the ride.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from ._disruptions import parse_time
from .const import (
    SAVED_TRIP_FALLBACK_HOURS,
    SAVED_TRIP_GRACE_MINUTES,
    SAVED_TRIP_MAX_BYTES,
    SAVED_TRIP_REFRESH_SECONDS,
    SAVED_TRIPS_MAX,
    SAVED_TRIPS_STORAGE_KEY,
    STORAGE_VERSION,
)


def trip_start(trip: dict[str, Any]) -> datetime | None:
    """Planned departure of the first leg."""
    legs = trip.get("legs") or []
    first = legs[0] if legs and isinstance(legs[0], dict) else {}
    return parse_time((first.get("origin") or {}).get("plannedDateTime"))


def trip_end(trip: dict[str, Any]) -> datetime | None:
    """When the traveller arrives: the last leg's actual, else planned, arrival."""
    legs = trip.get("legs") or []
    last = legs[-1] if legs and isinstance(legs[-1], dict) else {}
    destination = last.get("destination") or {}
    return parse_time(destination.get("actualDateTime")) or parse_time(
        destination.get("plannedDateTime")
    )


def is_over(record: dict[str, Any], now: datetime) -> bool:
    """True once the trip has been made and the grace period has passed."""
    end = trip_end(record.get("trip") or {})
    if end is not None:
        return now > end + timedelta(minutes=SAVED_TRIP_GRACE_MINUTES)
    saved = parse_time(record.get("saved_at"))
    return saved is None or now > saved + timedelta(hours=SAVED_TRIP_FALLBACK_HOURS)


def needs_refresh(record: dict[str, Any], now: datetime) -> bool:
    """True when the copy held for this trip is older than the refresh interval."""
    refreshed = parse_time(record.get("refreshed_at"))
    return refreshed is None or now - refreshed >= timedelta(
        seconds=SAVED_TRIP_REFRESH_SECONDS
    )


def valid_trip(ctx_recon: str, trip: Any) -> bool:
    """Accept only what the card can render: this trip, with legs, of sane size."""
    if not isinstance(trip, dict) or trip.get("ctxRecon") != ctx_recon:
        return False
    legs = trip.get("legs")
    if not isinstance(legs, list) or not legs or not all(isinstance(leg, dict) for leg in legs):
        return False
    return len(json.dumps(trip)) <= SAVED_TRIP_MAX_BYTES


class SavedTrips:
    """The saved trips of every user, in one small file under .storage."""

    def __init__(self, hass: HomeAssistant) -> None:
        self._store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, SAVED_TRIPS_STORAGE_KEY
        )
        self._by_user: dict[str, list[dict[str, Any]]] = {}

    async def async_load(self) -> None:
        """Read the file; anything that is not a list of records per user is dropped."""
        data = await self._store.async_load() or {}
        users = data.get("users") if isinstance(data, dict) else None
        self._by_user = {
            str(user): [r for r in records if isinstance(r, dict) and r.get("ctx_recon")]
            for user, records in (users or {}).items()
            if isinstance(records, list)
        }

    async def _async_save(self) -> None:
        await self._store.async_save({"users": self._by_user})

    async def async_remove_store(self) -> None:
        """Delete the file: used when the integration itself is removed."""
        self._by_user = {}
        await self._store.async_remove()

    def records(self, user_id: str) -> list[dict[str, Any]]:
        """This user's saved trips, earliest departure first."""
        far = datetime.max.replace(tzinfo=UTC)
        return sorted(
            self._by_user.get(user_id, []),
            key=lambda record: trip_start(record.get("trip") or {}) or far,
        )

    async def async_prune(self, now: datetime) -> None:
        """Forget every trip that is over, for all users."""
        kept = {
            user: [r for r in records if not is_over(r, now)]
            for user, records in self._by_user.items()
        }
        kept = {user: records for user, records in kept.items() if records}
        if kept != self._by_user:
            self._by_user = kept
            await self._async_save()

    async def async_add(
        self, user_id: str, ctx_recon: str, trip: dict[str, Any], now: datetime
    ) -> str | None:
        """Save a trip. Returns a problem key, or None when it is kept."""
        if not valid_trip(ctx_recon, trip):
            return "invalid_trip"
        records = self._by_user.setdefault(user_id, [])
        record = {
            "ctx_recon": ctx_recon,
            "saved_at": now.isoformat(),
            "refreshed_at": now.isoformat(),
            "trip": trip,
        }
        if is_over(record, now):
            return "already_over"
        existing = next((r for r in records if r["ctx_recon"] == ctx_recon), None)
        if existing is not None:
            existing.update(trip=trip, refreshed_at=record["refreshed_at"])
        elif len(records) >= SAVED_TRIPS_MAX:
            return "too_many"
        else:
            records.append(record)
        await self._async_save()
        return None

    async def async_remove(self, user_id: str, ctx_recon: str) -> None:
        """Forget one trip; an unknown one is not an error."""
        records = self._by_user.get(user_id, [])
        kept = [r for r in records if r["ctx_recon"] != ctx_recon]
        if len(kept) == len(records):
            return
        if kept:
            self._by_user[user_id] = kept
        else:
            self._by_user.pop(user_id, None)
        await self._async_save()

    async def async_update(
        self, user_id: str, fresh: dict[str, dict[str, Any]], now: datetime
    ) -> None:
        """Replace the held copies with what NS answered, keyed by ctxRecon."""
        if not fresh:
            return
        for record in self._by_user.get(user_id, []):
            trip = fresh.get(record["ctx_recon"])
            if trip is not None:
                # NS may hand back a new ctxRecon; the saved one stays the identity.
                record["trip"] = {**trip, "ctxRecon": record["ctx_recon"]}
                record["refreshed_at"] = now.isoformat()
        await self._async_save()
