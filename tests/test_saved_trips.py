"""Trips saved from the search card, per user, until arrival (v2.32.0)."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

import aiohttp
from homeassistant.core import HomeAssistant

from custom_components.ns_reisadvies import (
    _ws_save_trip,
    _ws_saved_trips,
    _ws_unsave_trip,
    async_remove_entry,
)
from custom_components.ns_reisadvies.const import (
    SAVED_TRIP_MAX_BYTES,
    SAVED_TRIP_REFRESH_SECONDS,
    SAVED_TRIPS_MAX,
    SAVED_TRIPS_STORAGE_KEY,
)
from custom_components.ns_reisadvies.coordinator import NSUpdateCoordinator
from custom_components.ns_reisadvies.saved_trips import (
    SavedTrips,
    is_over,
    needs_refresh,
    trip_end,
    trip_start,
    valid_trip,
)
from custom_components.ns_reisadvies.types import NSRuntimeData

list_inner = _ws_saved_trips.__wrapped__  # type: ignore[attr-defined]
save_inner = _ws_save_trip.__wrapped__  # type: ignore[attr-defined]
unsave_inner = _ws_unsave_trip.__wrapped__  # type: ignore[attr-defined]

NOW = datetime(2026, 12, 20, 9, 0, tzinfo=UTC)


def _trip(ctx: str = "CTX-1", depart: str = "2026-12-20T10:24:00+0100",
          arrive: str = "2026-12-20T10:51:00+0100", actual: str | None = None) -> dict:
    destination = {"name": "Utrecht Centraal", "plannedDateTime": arrive}
    if actual:
        destination["actualDateTime"] = actual
    return {
        "ctxRecon": ctx,
        "legs": [{
            "product": {"number": "1825", "categoryCode": "IC"},
            "origin": {"name": "Amsterdam Centraal", "plannedDateTime": depart},
            "destination": destination,
        }],
    }


def _resp(status, payload=None):
    r = MagicMock()
    r.status = status
    r.json = AsyncMock(return_value=payload if payload is not None else {})
    r.__aenter__ = AsyncMock(return_value=r)
    r.__aexit__ = AsyncMock(return_value=None)
    return r


def _conn(user: str = "user-a") -> MagicMock:
    conn = MagicMock()
    conn.user.id = user
    return conn


def _hass_with(saved: SavedTrips | None, coord: MagicMock | None = None) -> MagicMock:
    runtime = NSRuntimeData(saved_trips=saved)
    if coord is not None:
        runtime.coordinators = {"route": coord}
    entry = MagicMock()
    entry.runtime_data = runtime
    fake = MagicMock()
    fake.config_entries.async_entries.return_value = [entry]
    return fake


# --------------------------------------------------------------------
# pure rules
# --------------------------------------------------------------------

def test_start_and_end_come_from_the_first_and_last_leg() -> None:
    trip = _trip(actual="2026-12-20T10:58:00+0100")
    assert trip_start(trip) == datetime(2026, 12, 20, 9, 24, tzinfo=UTC)
    # A delayed arrival is the arrival that counts.
    assert trip_end(trip) == datetime(2026, 12, 20, 9, 58, tzinfo=UTC)
    assert trip_start({}) is None and trip_end({"legs": ["x"]}) is None


def test_a_trip_is_over_half_an_hour_after_arrival() -> None:
    record = {"trip": _trip(), "saved_at": NOW.isoformat()}
    arrival = datetime(2026, 12, 20, 9, 51, tzinfo=UTC)
    assert not is_over(record, arrival + timedelta(minutes=30))
    assert is_over(record, arrival + timedelta(minutes=31))


def test_a_trip_without_arrival_time_ends_a_day_after_saving() -> None:
    record = {"trip": {"legs": [{}]}, "saved_at": NOW.isoformat()}
    assert not is_over(record, NOW + timedelta(hours=23))
    assert is_over(record, NOW + timedelta(hours=25))
    assert is_over({"trip": {}}, NOW)


def test_refresh_is_due_before_the_cards_next_poll() -> None:
    record = {"refreshed_at": NOW.isoformat()}
    assert SAVED_TRIP_REFRESH_SECONDS < 60  # the card polls every 60 s
    assert not needs_refresh(record, NOW + timedelta(seconds=SAVED_TRIP_REFRESH_SECONDS - 1))
    assert needs_refresh(record, NOW + timedelta(seconds=SAVED_TRIP_REFRESH_SECONDS))
    assert needs_refresh({}, NOW)


def test_only_a_renderable_trip_of_sane_size_is_accepted() -> None:
    assert valid_trip("CTX-1", _trip())
    assert not valid_trip("OTHER", _trip())
    assert not valid_trip("CTX-1", {"ctxRecon": "CTX-1", "legs": []})
    assert not valid_trip("CTX-1", {"ctxRecon": "CTX-1", "legs": ["x"]})
    assert not valid_trip("CTX-1", "trip")
    big = _trip()
    big["notes"] = "x" * SAVED_TRIP_MAX_BYTES
    assert not valid_trip("CTX-1", big)


# --------------------------------------------------------------------
# the store
# --------------------------------------------------------------------

async def test_saved_trips_are_per_user_and_survive_a_restart(
    hass: HomeAssistant, hass_storage: dict,
) -> None:
    saved = SavedTrips(hass)
    await saved.async_load()
    later = _trip("CTX-2", depart="2026-12-20T12:24:00+0100", arrive="2026-12-20T12:51:00+0100")
    assert await saved.async_add("user-a", "CTX-2", later, NOW) is None
    assert await saved.async_add("user-a", "CTX-1", _trip(), NOW) is None
    assert await saved.async_add("user-b", "CTX-1", _trip(), NOW) is None

    again = SavedTrips(hass)
    await again.async_load()
    # Earliest departure first, whatever the order of saving.
    assert [r["ctx_recon"] for r in again.records("user-a")] == ["CTX-1", "CTX-2"]
    assert [r["ctx_recon"] for r in again.records("user-b")] == ["CTX-1"]
    assert again.records("nobody") == []
    assert SAVED_TRIPS_STORAGE_KEY in hass_storage


async def test_load_drops_what_is_not_a_record(hass: HomeAssistant, hass_storage: dict) -> None:
    hass_storage[SAVED_TRIPS_STORAGE_KEY] = {
        "version": 1, "key": SAVED_TRIPS_STORAGE_KEY,
        "data": {"users": {"user-a": [{"ctx_recon": "CTX-1", "trip": _trip()}, "junk", {}],
                           "user-b": "junk"}},
    }
    saved = SavedTrips(hass)
    await saved.async_load()
    assert len(saved.records("user-a")) == 1
    assert saved.records("user-b") == []


async def test_saving_twice_keeps_one_and_the_limit_is_enforced(hass: HomeAssistant) -> None:
    saved = SavedTrips(hass)
    await saved.async_load()
    for number in range(SAVED_TRIPS_MAX):
        assert await saved.async_add("u", f"CTX-{number}", _trip(f"CTX-{number}"), NOW) is None
    assert await saved.async_add("u", "CTX-0", _trip("CTX-0"), NOW) is None
    assert len(saved.records("u")) == SAVED_TRIPS_MAX
    assert await saved.async_add("u", "CTX-new", _trip("CTX-new"), NOW) == "too_many"
    await saved.async_remove("u", "CTX-0")
    assert len(saved.records("u")) == SAVED_TRIPS_MAX - 1
    assert await saved.async_add("u", "CTX-x", {"ctxRecon": "CTX-x"}, NOW) == "invalid_trip"
    past = NOW + timedelta(days=1)
    assert await saved.async_add("v", "CTX-1", _trip(), past) == "already_over"
    assert saved.records("v") == []


async def test_remove_and_prune(hass: HomeAssistant) -> None:
    saved = SavedTrips(hass)
    await saved.async_load()
    await saved.async_add("u", "CTX-1", _trip(), NOW)
    await saved.async_add("u", "CTX-2", _trip("CTX-2", arrive="2026-12-20T14:00:00+0100"), NOW)
    await saved.async_add("w", "CTX-1", _trip(), NOW)

    await saved.async_remove("u", "unknown")
    await saved.async_prune(NOW)
    assert len(saved.records("u")) == 2

    # 11:30 CET: the 10:51 arrival is over, the 14:00 one is not.
    await saved.async_prune(datetime(2026, 12, 20, 10, 30, tzinfo=UTC))
    assert [r["ctx_recon"] for r in saved.records("u")] == ["CTX-2"]
    assert saved.records("w") == []

    await saved.async_remove("u", "CTX-2")
    assert saved.records("u") == []


async def test_update_replaces_the_copy_and_keeps_the_identity(hass: HomeAssistant) -> None:
    saved = SavedTrips(hass)
    await saved.async_load()
    await saved.async_add("u", "CTX-1", _trip(), NOW)
    fresh = _trip("CTX-renamed", actual="2026-12-20T11:05:00+0100")
    later = NOW + timedelta(minutes=5)
    await saved.async_update("u", {}, later)
    await saved.async_update("u", {"CTX-1": fresh, "CTX-unknown": fresh}, later)
    record = saved.records("u")[0]
    assert record["trip"]["ctxRecon"] == "CTX-1"
    assert record["trip"]["legs"][0]["destination"]["actualDateTime"].startswith("2026-12-20T11:05")
    assert record["refreshed_at"] == later.isoformat()


async def test_removing_the_integration_removes_the_file(
    hass: HomeAssistant, hass_storage: dict,
) -> None:
    saved = SavedTrips(hass)
    await saved.async_load()
    await saved.async_add("u", "CTX-1", _trip(), NOW)
    assert SAVED_TRIPS_STORAGE_KEY in hass_storage
    await async_remove_entry(hass, MagicMock())
    assert SAVED_TRIPS_STORAGE_KEY not in hass_storage


# --------------------------------------------------------------------
# asking NS for the current state
# --------------------------------------------------------------------

def _coord(hass: HomeAssistant, **kw) -> NSUpdateCoordinator:
    coord = NSUpdateCoordinator(
        hass, **{"api_key": "k", "from_station": "A", "to_station": "B", **kw}
    )
    coord._store = MagicMock()
    coord._store.async_save = AsyncMock()
    return coord


async def test_fetch_returns_what_ns_knows_and_skips_the_rest(hass: HomeAssistant) -> None:
    coord = _coord(hass)
    coord._session = MagicMock()
    coord._session.get = MagicMock(side_effect=[
        _resp(200, _trip("CTX-1")), _resp(404), _resp(200, {"no": "legs"}),
        TimeoutError(), aiohttp.ClientError("down"),
    ])
    fresh = await coord.async_fetch_saved_trips(["CTX-1", "gone", "odd", "slow", "down"])
    assert list(fresh) == ["CTX-1"]
    assert coord._session.get.call_args_list[0].kwargs["params"] == {"ctxRecon": "CTX-1"}


async def test_fetch_asks_nothing_without_a_key_or_trips(hass: HomeAssistant) -> None:
    coord = _coord(hass, api_key="")
    coord._session = MagicMock()
    assert await coord.async_fetch_saved_trips(["CTX-1"]) == {}
    assert await _coord(hass).async_fetch_saved_trips([]) == {}
    coord._session.get.assert_not_called()


# --------------------------------------------------------------------
# the websocket commands
# --------------------------------------------------------------------

async def _store_with(hass: HomeAssistant, *trips: dict, user: str = "user-a") -> SavedTrips:
    saved = SavedTrips(hass)
    await saved.async_load()
    for trip in trips:
        assert await saved.async_add(user, trip["ctxRecon"], trip, NOW) is None
    return saved


async def test_ws_save_list_and_unsave_for_the_calling_user(
    hass: HomeAssistant, freezer,
) -> None:
    freezer.move_to(NOW)
    saved = await _store_with(hass)
    fake = _hass_with(saved)

    conn = _conn("user-a")
    await save_inner(fake, conn, {"id": 1, "ctx_recon": "CTX-1", "trip": _trip()})
    answer = conn.send_result.call_args[0][1]
    assert answer["problem"] is None and len(answer["trips"]) == 1

    other = _conn("user-b")
    await list_inner(fake, other, {"id": 2})
    assert other.send_result.call_args[0][1] == {"trips": []}

    await unsave_inner(fake, conn, {"id": 3, "ctx_recon": "CTX-1"})
    assert conn.send_result.call_args[0][1] == {"trips": []}


async def test_ws_save_reports_a_problem(hass: HomeAssistant, freezer) -> None:
    freezer.move_to(NOW)
    conn = _conn()
    await save_inner(
        _hass_with(await _store_with(hass)), conn,
        {"id": 1, "ctx_recon": "CTX-1", "trip": {"ctxRecon": "CTX-1"}},
    )
    assert conn.send_result.call_args[0][1] == {"trips": [], "problem": "invalid_trip"}


async def test_ws_list_refreshes_only_a_stale_copy(
    hass: HomeAssistant, freezer,
) -> None:
    freezer.move_to(NOW)
    saved = await _store_with(hass, _trip())
    delayed = _trip(actual="2026-12-20T11:05:00+0100")
    coord = MagicMock()
    coord.async_fetch_saved_trips = AsyncMock(return_value={"CTX-1": delayed})
    fake = _hass_with(saved, coord)

    conn = _conn()
    await list_inner(fake, conn, {"id": 1})
    coord.async_fetch_saved_trips.assert_not_awaited()

    freezer.move_to(NOW + timedelta(seconds=61))
    await list_inner(fake, conn, {"id": 2})
    coord.async_fetch_saved_trips.assert_awaited_once_with(["CTX-1"])
    shown = conn.send_result.call_args[0][1]["trips"][0]
    assert shown["legs"][0]["destination"]["actualDateTime"].startswith("2026-12-20T11:05")


async def test_ws_list_keeps_the_last_copy_when_ns_is_silent_or_no_route_is_loaded(
    hass: HomeAssistant, freezer,
) -> None:
    freezer.move_to(NOW)
    saved = await _store_with(hass, _trip())
    coord = MagicMock()
    coord.async_fetch_saved_trips = AsyncMock(return_value={})
    freezer.move_to(NOW + timedelta(minutes=5))

    for fake in (_hass_with(saved, coord), _hass_with(saved)):
        conn = _conn()
        await list_inner(fake, conn, {"id": 1})
        assert len(conn.send_result.call_args[0][1]["trips"]) == 1


async def test_ws_list_forgets_a_trip_that_is_over(hass: HomeAssistant, freezer) -> None:
    freezer.move_to(NOW)
    saved = await _store_with(hass, _trip())
    # 11:22 CET, 31 minutes after the 10:51 arrival.
    freezer.move_to(datetime(2026, 12, 20, 10, 22, tzinfo=UTC))
    conn = _conn()
    await list_inner(_hass_with(saved), conn, {"id": 1})
    assert conn.send_result.call_args[0][1] == {"trips": []}
    assert saved.records("user-a") == []


async def test_ws_commands_need_a_hub() -> None:
    fake = MagicMock()
    fake.config_entries.async_entries.return_value = []
    for inner, msg in (
        (list_inner, {"id": 1}),
        (save_inner, {"id": 1, "ctx_recon": "CTX-1", "trip": _trip()}),
        (unsave_inner, {"id": 1, "ctx_recon": "CTX-1"}),
    ):
        conn = _conn()
        await inner(fake, conn, msg)
        assert conn.send_error.call_args[0][1] == "no_hub"
