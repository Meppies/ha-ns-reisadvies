"""NS Reisadvies integration.

v2 architecture: ONE hub config entry holds the integration-wide
options (api_key, scan interval, favourite retention, fetch
composition). Each route lives as a subentry under the hub
(from_station / to_station). Per-route coordinators are managed
in async_setup_entry below.

Legacy v1 installs (one ConfigEntry per route) are migrated to
this hub+subentries layout in async_migrate_entry. The migration
preserves sensor entity_ids by rewriting unique_id mappings in
the entity registry.
"""
from __future__ import annotations

import json
import logging
import os
import secrets
import time as _time
from datetime import UTC, timedelta
from pathlib import Path
from types import MappingProxyType
from typing import Any

import voluptuous as vol
from homeassistant.components import lovelace, websocket_api
from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_call_later, async_track_time_interval
from homeassistant.helpers.typing import ConfigType
from homeassistant.loader import async_get_integration
from homeassistant.util import dt as dt_util

from ._disruptions import affecting, of_types, station_keys_of
from ._live import position_along
from .const import (
    CONF_API_KEY,
    CONF_DISRUPTIONS,
    CONF_FAV_HOURS,
    CONF_FAV_TRACK_SECONDS,
    CONF_FETCH_COMPOSITION,
    CONF_FILTER_DATE,
    CONF_FILTER_DAYS,
    CONF_FILTER_TIME,
    CONF_FILTER_TRAIN_TYPES,
    CONF_FILTER_WINDOW_MINUTES,
    CONF_FROM_STATION,
    CONF_LIVE_MAP_REFRESH_SECONDS,
    CONF_LIVE_SENSORS,
    CONF_LIVE_TRAIN_MAP,
    CONF_MINUTES_TO_STATION,
    CONF_ROUTE_NAME,
    CONF_SCAN_INTERVAL,
    CONF_TO_STATION,
    CONF_TRACK_FAVOURITES,
    CONFIG_ENTRY_VERSION,
    DEFAULT_DISRUPTIONS,
    DEFAULT_FAV_HOURS,
    DEFAULT_FAV_TRACK_SECONDS,
    DEFAULT_FETCH_COMPOSITION,
    DEFAULT_FILTER_WINDOW_MINUTES,
    DEFAULT_LIVE_MAP_REFRESH_SECONDS,
    DEFAULT_LIVE_SENSORS,
    DEFAULT_LIVE_TRAIN_MAP,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_TRACK_FAVOURITES,
    DOMAIN,
    SUBENTRY_TYPE_ROUTE,
)
from .coordinator import NSUpdateCoordinator
from .saved_trips import SavedTrips, needs_refresh
from .types import NSConfigEntry, NSRuntimeData

# Hub-wide options keys — these are the entries that move from
# ConfigEntry.data (v2 layout) to ConfigEntry.options (v3 layout). Used
# by the v2→v3 migration and by async_setup_entry to read settings.
_OPTION_KEYS: tuple[str, ...] = (
    CONF_SCAN_INTERVAL,
    CONF_FAV_HOURS,
    CONF_FETCH_COMPOSITION,
    CONF_LIVE_TRAIN_MAP,
    CONF_LIVE_MAP_REFRESH_SECONDS,
    CONF_TRACK_FAVOURITES,
    CONF_FAV_TRACK_SECONDS,
)


def _start_favourite_tracking(
    hass: HomeAssistant,
    entry: NSConfigEntry,
    coordinators: dict[str, NSUpdateCoordinator],
) -> None:
    """Schedule background favourite polling for every route.

    Each coordinator owns its own interval and cancels it when the entry
    unloads, so turning the option off (which reloads the entry) stops
    every background fetch. The immediate run gives the trackers a
    position straight away instead of after the first interval.
    """
    for coordinator in coordinators.values():
        coordinator.async_start_favourite_tracking()
        entry.async_on_unload(coordinator.async_stop_favourite_tracking)
        hass.async_create_task(coordinator.async_refresh_favourite_positions())


def _option(entry: NSConfigEntry, key: str, default: Any) -> Any:
    """Read a hub option, preferring options over data.

    After the v2→v3 migration, configurable settings live on
    ``entry.options``. Older installs may still have them on
    ``entry.data`` if the migration hasn't run yet on a given boot —
    fall back so we never blow up on a half-migrated entry.
    """
    if entry.options and key in entry.options:
        return entry.options[key]
    if key in entry.data:
        return entry.data[key]
    return default

_LOGGER = logging.getLogger(__name__)

PLATFORMS = [
    Platform.SENSOR,
    Platform.BINARY_SENSOR,
    Platform.EVENT,
    Platform.DEVICE_TRACKER,
]
CARD_URL = "/ns_reisadvies/ns-reisadvies-card.js"
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

RAIL_FILE = "rail.geojson"
RAIL_REFRESH_INTERVAL = timedelta(days=7)
RAIL_MAX_AGE_SECONDS = 7 * 24 * 3600


# ---------------------------------------------------------------------------
# Migration: v1 multi-entry → v2 single hub + subentries.
# ---------------------------------------------------------------------------


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Migrate older entry layouts up to the current schema.

    Migrations are idempotent and chained — each step lifts the entry
    one version forward.
    """
    if entry.version >= CONFIG_ENTRY_VERSION:
        return True

    _LOGGER.info(
        "Migrating NS Reisadvies entry %s from v%s to v%s",
        entry.entry_id, entry.version, CONFIG_ENTRY_VERSION,
    )

    # ---- v2 → v3 ----------------------------------------------------------
    # Move hub-wide configurable options from ConfigEntry.data (legacy
    # layout: everything in `data`) to ConfigEntry.options (correct
    # layout per the Bronze "ConfigEntry.data and ConfigEntry.options"
    # quality-scale rule). ConfigEntry.data should only carry the
    # credentials and immutable setup fields.
    if entry.version == 2:
        new_data: dict[str, Any] = dict(entry.data)
        new_options: dict[str, Any] = dict(entry.options or {})
        for key in _OPTION_KEYS:
            if key in new_data and key not in new_options:
                new_options[key] = new_data.pop(key)
        hass.config_entries.async_update_entry(
            entry, data=new_data, options=new_options, version=3,
        )
        _LOGGER.debug(
            "v2→v3 migration complete: moved %d option(s) to entry.options",
            len(new_options),
        )
        return True

    # ---- v1 → v2 (legacy multi-entry → hub + subentries) ------------------
    # Sort all v1 entries: oldest becomes the hub.
    legacy = [
        e for e in hass.config_entries.async_entries(DOMAIN)
        if e.version == 1
    ]
    legacy.sort(key=lambda e: e.entry_id)

    if not legacy:
        # No legacy entries — nothing to migrate. Returning True signals
        # success and HA stamps the new version automatically.
        return True

    primary = legacy[0]

    # Only the primary actually does the migration. For non-primary
    # legacy entries we just return True and let HA update the
    # version-marker; the primary will then remove them in its own
    # migrate_entry call.
    if entry.entry_id != primary.entry_id:
        return True

    # Build hub data from primary's options + data
    def _opt(e: ConfigEntry, key: str, default: Any) -> Any:
        if e.options and key in e.options:
            return e.options[key]
        if key in e.data:
            return e.data[key]
        return default

    hub_data = {
        CONF_API_KEY: _opt(primary, CONF_API_KEY, ""),
        CONF_SCAN_INTERVAL: int(_opt(primary, CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)),
        CONF_FAV_HOURS: int(_opt(primary, CONF_FAV_HOURS, DEFAULT_FAV_HOURS)),
        CONF_FETCH_COMPOSITION: bool(_opt(primary, CONF_FETCH_COMPOSITION, DEFAULT_FETCH_COMPOSITION)),
    }

    # Build subentries from EVERY legacy entry, including primary
    subentries = []
    legacy_id_to_route: dict[str, tuple[str, str]] = {}
    for legacy_entry in legacy:
        from_st = legacy_entry.data.get(CONF_FROM_STATION)
        to_st = legacy_entry.data.get(CONF_TO_STATION)
        if not from_st or not to_st:
            continue
        unique_id = f"{from_st}_{to_st}".lower()
        subentries.append(
            ConfigSubentry(
                data=MappingProxyType({
                    CONF_FROM_STATION: from_st,
                    CONF_TO_STATION: to_st,
                }),
                subentry_type=SUBENTRY_TYPE_ROUTE,
                title=f"{from_st} → {to_st}",
                unique_id=unique_id,
            )
        )
        legacy_id_to_route[legacy_entry.entry_id] = (from_st, to_st)

    # Update the entity registry: old sensor unique_id was the legacy
    # entry's entry_id. Map each to the new deterministic id so that
    # sensor.ns_<from>_<to> entity_ids stay the same.
    ent_reg = er.async_get(hass)
    for legacy_entry in legacy:
        route = legacy_id_to_route.get(legacy_entry.entry_id)
        if not route:
            continue
        new_uid = f"{route[0]}_{route[1]}".lower()
        for entity in er.async_entries_for_config_entry(ent_reg, legacy_entry.entry_id):
            try:
                ent_reg.async_update_entity(
                    entity.entity_id,
                    new_unique_id=new_uid,
                    config_entry_id=primary.entry_id,
                )
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Could not move entity %s to hub: %s", entity.entity_id, err)

    # Update primary into the hub: new title, data, subentries.
    # The version is stamped automatically when this function returns
    # True — no need to pass version= here.
    hass.config_entries.async_update_entry(
        primary,
        title="NS Reisadvies",
        data=hub_data,
        options={},
    )

    # Add subentries one by one — async_update_entry doesn't take
    # subentries directly, but async_add_subentry does.
    for sub in subentries:
        try:
            hass.config_entries.async_add_subentry(primary, sub)
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Could not add subentry %s: %s", sub.title, err)

    # Schedule removal of the OTHER legacy entries; primary stays as hub.
    for legacy_entry in legacy[1:]:
        hass.async_create_task(
            hass.config_entries.async_remove(legacy_entry.entry_id)
        )

    return True


# ---------------------------------------------------------------------------
# Setup / unload.
# ---------------------------------------------------------------------------


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the integration's own action once, when it starts.

    ``refresh_rail_cache`` force-rebuilds the cached ProRail rail
    network (the live map draws straight lines without it). It lives
    here rather than in ``async_setup_entry`` (quality-scale rule
    ``action-setup``), so it exists while the hub is not loaded and
    an automation that calls it gets a clear error instead of an
    unknown action.
    """

    async def _service_refresh_rail_cache(_call: ServiceCall) -> None:
        coord = _any_coordinator(hass)
        if coord is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="no_route_loaded",
            )
        _LOGGER.info("NS Reisadvies: manual rail cache refresh requested")
        await _async_refresh_rail_cache(hass, coord, force=True)

    hass.services.async_register(
        DOMAIN, "refresh_rail_cache", _service_refresh_rail_cache,
    )
    return True


async def _recover_subentries_from_storage(
    hass: HomeAssistant, entry: ConfigEntry
) -> None:
    """If the hub has no route subentries (e.g. because a v1->v2
    migration partially failed) but the per-route Store files are
    still on disk, reconstruct subentries from those file names.
    """
    if entry.subentries:
        return

    from .stations import STATIONS
    station_lookup = {s.lower(): s for s in STATIONS}
    storage_dir = hass.config.path(".storage")

    try:
        files = await hass.async_add_executor_job(os.listdir, storage_dir)
    except Exception:  # noqa: BLE001
        return

    routes: list[tuple[str, str]] = []
    for fname in files:
        if not fname.startswith("ns_reisadvies_tracked_trips_"):
            continue
        rest = fname[len("ns_reisadvies_tracked_trips_"):]
        # Try splits matching known station names. Stations may
        # contain underscores after sanitisation; iterate possible
        # split points and verify both halves against the lookup.
        parts = rest.split("_")
        found = False
        for i in range(1, len(parts)):
            fr = "_".join(parts[:i]).replace("_", " ")
            to = "_".join(parts[i:]).replace("_", " ")
            if fr.lower() in station_lookup and to.lower() in station_lookup:
                routes.append((station_lookup[fr.lower()], station_lookup[to.lower()]))
                found = True
                break
        if not found and len(parts) == 2:
            # Last-resort: assume the simple two-part case
            routes.append((parts[0], parts[1]))

    if not routes:
        return

    _LOGGER.warning(
        "Hub has no subentries; reconstructing %d route(s) from storage", len(routes)
    )
    for fr, to in routes:
        try:
            sub = ConfigSubentry(
                data=MappingProxyType(
                    {CONF_FROM_STATION: fr, CONF_TO_STATION: to}
                ),
                subentry_type=SUBENTRY_TYPE_ROUTE,
                title=f"{fr} → {to}",
                unique_id=f"{fr}_{to}".lower(),
            )
            hass.config_entries.async_add_subentry(entry, sub)
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Could not recover subentry %s -> %s: %s", fr, to, err)


async def async_setup_entry(hass: HomeAssistant, entry: NSConfigEntry) -> bool:
    """Set up the hub: build a coordinator per route subentry.

    Per the Bronze quality-scale rule ``runtime-data``, all per-entry
    runtime state lives on ``entry.runtime_data`` (typed via
    ``NSRuntimeData``). The hub-wide registrations that are scoped to
    a single Home Assistant process — WebSocket commands, the static
    path and the Lovelace resource — still live in ``hass.data[DOMAIN]``
    because they need to outlive a single entry reload
    (``single_config_entry: true`` ensures we only ever have one entry,
    and re-registering them on every setup would either error or leak).
    The train-level fetch caches live in a dedicated
    ``hass.data[DOMAIN]["shared_cache"]`` sub-bucket which *is* dropped
    on unload, and every timer started here is registered with
    ``entry.async_on_unload``.
    """
    hass.data.setdefault(DOMAIN, {})
    runtime = NSRuntimeData()

    # Self-heal: if a previous (failed) migration left the hub without
    # subentries, try to rebuild them from the per-route Store files.
    await _recover_subentries_from_storage(hass, entry)

    # Hub-wide config: credentials live on entry.data, all configurable
    # settings live on entry.options (post-v2→v3 migration). The
    # _option() helper falls back to entry.data if a v2 install hasn't
    # been migrated yet.
    api_key = str(entry.data.get(CONF_API_KEY) or "")
    scan_interval = int(_option(entry, CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL))
    fav_hours = int(_option(entry, CONF_FAV_HOURS, DEFAULT_FAV_HOURS))
    fetch_composition = bool(
        _option(entry, CONF_FETCH_COMPOSITION, DEFAULT_FETCH_COMPOSITION)
    )
    live_train_map = bool(_option(entry, CONF_LIVE_TRAIN_MAP, DEFAULT_LIVE_TRAIN_MAP))
    live_map_refresh = int(_option(
        entry, CONF_LIVE_MAP_REFRESH_SECONDS, DEFAULT_LIVE_MAP_REFRESH_SECONDS,
    ))

    runtime.live_train_map_enabled = live_train_map
    runtime.live_map_refresh_seconds = max(5, min(60, live_map_refresh))

    # v2.18.0: favourite tracking. Off by default; when on, each route's
    # coordinator polls positions for its own pinned favourites and the
    # device_tracker platform publishes them.
    track_favourites = bool(
        _option(entry, CONF_TRACK_FAVOURITES, DEFAULT_TRACK_FAVOURITES)
    )
    favourite_track_seconds = int(_option(
        entry, CONF_FAV_TRACK_SECONDS, DEFAULT_FAV_TRACK_SECONDS,
    ))
    runtime.track_favourites_enabled = track_favourites
    runtime.favourite_track_seconds = favourite_track_seconds
    watch_disruptions = bool(_option(entry, CONF_DISRUPTIONS, DEFAULT_DISRUPTIONS))
    # v2.28.0: live automation sensors for each route's focus trip.
    live_sensors = bool(_option(entry, CONF_LIVE_SENSORS, DEFAULT_LIVE_SENSORS))

    # Coordinator per subentry. Stored on runtime.coordinators so the
    # sensor platform can pick them up via entry.runtime_data.
    coordinators: dict[str, NSUpdateCoordinator] = {}
    for subentry_id, subentry in (entry.subentries or {}).items():
        if subentry.subentry_type != SUBENTRY_TYPE_ROUTE:
            continue
        from_st = subentry.data.get(CONF_FROM_STATION)
        to_st = subentry.data.get(CONF_TO_STATION)
        if not from_st or not to_st:
            continue
        coordinator = NSUpdateCoordinator(
            hass,
            entry=entry,
            api_key=api_key,
            from_station=from_st,
            to_station=to_st,
            route_name=str(subentry.data.get(CONF_ROUTE_NAME) or ""),
            scan_interval_minutes=scan_interval,
            fav_hours=fav_hours,
            fetch_composition=fetch_composition,
            track_favourites=track_favourites,
            favourite_track_seconds=favourite_track_seconds,
            disruptions=watch_disruptions,
            live_sensors=live_sensors,
            minutes_to_station=int(subentry.data.get(CONF_MINUTES_TO_STATION, 0) or 0),
            filter_days=subentry.data.get(CONF_FILTER_DAYS),
            filter_time=subentry.data.get(CONF_FILTER_TIME),
            filter_window_minutes=int(
                subentry.data.get(
                    CONF_FILTER_WINDOW_MINUTES, DEFAULT_FILTER_WINDOW_MINUTES,
                )
            ),
            filter_date=subentry.data.get(CONF_FILTER_DATE),
            filter_train_types=subentry.data.get(CONF_FILTER_TRAIN_TYPES
            ),
        )
        await coordinator.async_load_tracked()
        # Use async_refresh (which never throws) instead of
        # async_config_entry_first_refresh: a transient NS API outage
        # (HTTP 5xx) on first boot would otherwise put the WHOLE entry in
        # setup_retry, so all our sensors disappear and the user's
        # Lovelace cards show "Configuration error" until NS recovers.
        # async_refresh logs the failure but keeps coordinator.data=None,
        # so the sensor exists in "No trips" state and the UI stays alive
        # while the periodic update retries on its own.
        await coordinator.async_refresh()
        coordinators[subentry_id] = coordinator
        entry.async_on_unload(coordinator.async_stop_focus_tick)

    runtime.coordinators = coordinators
    runtime.saved_trips = SavedTrips(hass)
    await runtime.saved_trips.async_load()
    entry.runtime_data = runtime

    # Backfill: link existing entities to their subentry by unique_id.
    # Entities created before HA's subentry-aware async_add_entities have
    # config_subentry_id=None; this rewrites them so HA tracks the link
    # and the entity is shown under the right subentry in the UI.
    _backfill_entity_subentries(hass, entry)

    # WebSocket commands for the live-train map. Registered once per HA
    # (websocket_api.async_register_command rejects duplicates). We
    # track this via hass.data because the registration outlives the
    # entry's runtime_data.
    if not hass.data[DOMAIN].get("_ws_registered"):
        websocket_api.async_register_command(hass, _ws_track_train_start)
        websocket_api.async_register_command(hass, _ws_track_train_poll)
        websocket_api.async_register_command(hass, _ws_track_train_stop)
        websocket_api.async_register_command(hass, _ws_train_progress)
        websocket_api.async_register_command(hass, _ws_stations)
        websocket_api.async_register_command(hass, _ws_search)
        websocket_api.async_register_command(hass, _ws_saved_trips)
        websocket_api.async_register_command(hass, _ws_save_trip)
        websocket_api.async_register_command(hass, _ws_unsave_trip)
        websocket_api.async_register_command(hass, _ws_disruptions)
        hass.data[DOMAIN]["_ws_registered"] = True

    # Schedule the rail-cache refresh. Runs ~5s after setup so the
    # integration finishes booting first, then weekly. v2.15.5:
    # shortened from 30s to 5s and re-runs forcefully on every boot
    # when the cache file is missing (e.g. cleared during HACS
    # update or never written because the very first ProRail fetch
    # failed). Also exposes `ns_reisadvies.refresh_rail_cache` so the
    # user can trigger a manual rebuild from Developer Tools when the
    # public ProRail endpoint had a transient outage.
    #
    # Both timers are bound to the config entry: they are cancelled
    # when the entry unloads and rescheduled when it sets up again, so
    # they can never outlive the entry — and the rescheduled initial
    # refresh covers the "cache went missing during the reload" case
    # too. The coordinator is resolved at call time (not captured), so
    # a reload that changed the routes is always handled by the
    # current set.
    async def _periodic_rail_refresh(_now: Any = None) -> None:
        coord = _any_coordinator(hass)
        if coord is not None:
            await _async_refresh_rail_cache(hass, coord)

    async def _initial_rail_refresh(_now: Any = None) -> None:  # pragma: no cover
        # Force a fresh download on every boot when the file is
        # missing — much friendlier than waiting a week for the
        # next scheduled refresh after a failed first attempt.
        coord = _any_coordinator(hass)
        if coord is None:
            return
        www_dir = hass.config.path("custom_components/ns_reisadvies/www")
        target = Path(www_dir) / RAIL_FILE
        try:
            missing = not target.exists()
        except OSError:
            missing = True
        await _async_refresh_rail_cache(hass, coord, force=missing)

    entry.async_on_unload(async_call_later(hass, 5, _initial_rail_refresh))
    entry.async_on_unload(
        async_track_time_interval(
            hass, _periodic_rail_refresh, RAIL_REFRESH_INTERVAL,
        )
    )

    # The manual `refresh_rail_cache` action is registered once in
    # `async_setup`, so it exists whether or not the hub is loaded.

    # v2.18.0: start the favourite position tracking. Each coordinator
    # schedules its own interval and cancels it when the entry unloads,
    # so switching the option off (which reloads the entry) stops every
    # background fetch. One immediate run gives the trackers a position
    # straight away instead of after the first interval.
    if track_favourites:
        _start_favourite_tracking(hass, entry, coordinators)

    # Static path + Lovelace card auto-registration (one-shot per HA).
    await _async_register_static_paths(hass)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    entry.async_on_unload(entry.add_update_listener(_async_update_listener))

    return True


# ---------------------------------------------------------------------------
# Live-train-map WebSocket commands.
# ---------------------------------------------------------------------------
#
# These commands let the card open a map dialog. Positions flow over the
# WebSocket alone: the start and poll results carry the train position and
# the stop list, and the card draws the dialog from those. Nothing is
# written to the state machine — an earlier design mirrored the session
# as transient `device_tracker` states so ha-map could plot them, but a
# live session rewrites those states several times a minute, and since
# Home Assistant 2024.4 the recorder persists every state change by
# default. That made every open map dialog a steady stream of database
# rows for tombstones nothing in the bundled card ever reads.
#
# Session shape (entry.runtime_data.live_sessions[sid]):
#   {
#     "train_number": "5710",
#     "anchor": <iso | None>,
#     "leg_points": [(lat, lng), ...],
#     "cleanup": <CALLBACK>,   # auto-cleanup timer, see _arm_cleanup
#   }
#
# The start result still reports `train_entity_id` (always None) and
# `stop_entity_ids` (always empty) for API compatibility with cards
# written against the older versions.


def _hub_entry(hass: HomeAssistant) -> NSConfigEntry | None:
    """Return the (single) NS Reisadvies hub config entry, or None.

    With ``single_config_entry: true`` set in the manifest, there is at
    most one entry; we return it whenever the integration is loaded.
    """
    for entry in hass.config_entries.async_entries(DOMAIN):
        return entry  # type: ignore[return-value]
    return None


def _runtime(hass: HomeAssistant) -> NSRuntimeData | None:
    """Return runtime_data of the loaded hub entry, or None if not up."""
    entry = _hub_entry(hass)
    if entry is None:
        return None
    return getattr(entry, "runtime_data", None)


def _live_sessions(hass: HomeAssistant) -> dict[str, dict[str, Any]]:
    """Return the per-HA live-train-map session map.

    Backed by ``entry.runtime_data.live_sessions`` so it is torn down on
    integration unload. If the entry isn't loaded yet (e.g. an early WS
    callback) we fall back to a process-local dict to avoid crashes.
    """
    runtime = _runtime(hass)
    if runtime is not None:
        return runtime.live_sessions
    fallback: dict[str, dict[str, Any]] = (
        hass.data.setdefault(DOMAIN, {}).setdefault("_live_sessions", {})
    )
    return fallback


def _any_coordinator(hass: HomeAssistant) -> NSUpdateCoordinator | None:
    """Return any per-route coordinator (they all share the api_key)."""
    runtime = _runtime(hass)
    if runtime is None:
        return None
    for coord in runtime.coordinators.values():
        return coord
    return None


def _resolve_stops(stops: list[dict[str, Any]], geo: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Normalise the stop list the card sent, falling back to the
    /v2/stations geo cache only when the stop did not include lat/lng.

    NS' /v3/trips response already carries lat/lng on every leg.stops
    entry, so the cache is just a backstop for older HA cards or for
    callers that strip coordinates client-side. Each stop also keeps
    `passed` (derived by the card from actualDepartureDateTime) and
    `uicCode` so the WS handler can validate the train position.
    """
    by_name = {v["name"].casefold(): v for v in geo.values()}
    from datetime import datetime
    now = datetime.now(UTC)

    def _passed_from_iso(value: str | None) -> bool:
        if not value:
            return False
        try:
            # Python 3.11+ fromisoformat() understands the trailing "Z"
            # of NS/ProRail ISO timestamps natively.
            parsed = datetime.fromisoformat(str(value))
        except (TypeError, ValueError):
            return False
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return parsed < now

    out: list[dict[str, Any]] = []
    for s in stops or []:
        name = (s.get("name") or "").strip()
        uic = (s.get("uicCode") or s.get("code") or "").upper()
        lat = s.get("lat")
        lng = s.get("lng")
        if (lat is None or lng is None) and (uic in geo or name.casefold() in by_name):
            match = geo.get(uic) or by_name.get(name.casefold())
            if match:
                lat = match["lat"]
                lng = match["lng"]
                if not name:
                    name = match["name"]
        passed = bool(s.get("passed"))
        if not passed:
            passed = _passed_from_iso(
                s.get("actualDepartureDateTime")
                or s.get("plannedDepartureDateTime")
            )
        out.append({
            "name": name or uic,
            "lat": float(lat) if lat is not None else None,
            "lng": float(lng) if lng is not None else None,
            "uicCode": uic,
            "passed": passed,
        })
    return out


def _cleanup_session(hass: HomeAssistant, session_id: str) -> None:
    """Drop a live-map session and cancel its auto-cleanup timer.

    Nothing to remove from the state machine — sessions never write
    transient states (see the block comment above the WS commands).
    """
    sessions = _live_sessions(hass)
    sess = sessions.pop(session_id, None)
    if not sess:
        return
    cancel = sess.get("cleanup")
    if cancel:
        try:
            cancel()
        except Exception:  # noqa: BLE001  # pragma: no cover
            pass


def _arm_cleanup(hass: HomeAssistant, session_id: str, seconds: int = 600) -> None:
    """Schedule auto-cleanup if no poll arrives within `seconds`."""
    sessions = _live_sessions(hass)
    sess = sessions.get(session_id)
    if not sess:
        return
    cancel = sess.get("cleanup")
    if cancel:
        try:
            cancel()
        except Exception:  # noqa: BLE001  # pragma: no cover
            pass

    @callback
    def _fire(_now: Any) -> None:
        _LOGGER.debug("Auto-cleaning live train session %s", session_id)
        _cleanup_session(hass, session_id)

    sess["cleanup"] = async_call_later(hass, seconds, _fire)


@websocket_api.websocket_command(
    {
        vol.Required("type"): "ns_reisadvies/track_train_start",
        vol.Required("train_number"): vol.Any(str, int),
        vol.Optional("stops", default=[]): list,
        vol.Optional("anchor"): vol.Any(str, None),
    }
)
@websocket_api.async_response
async def _ws_track_train_start(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    coord = _any_coordinator(hass)
    if coord is None:
        connection.send_error(msg["id"], "no_hub", "NS Reisadvies hub not loaded")
        return

    train_number = str(msg["train_number"])
    raw_stops: list[dict[str, Any]] = msg.get("stops") or []
    anchor_iso: str | None = msg.get("anchor") or None

    geo = await coord.async_fetch_stations_geo()
    # Start from the user's leg (always safe; comes with lat/lng and
    # actualDepartureDateTime baked in). Then try /v2/journey for the
    # FULL train run (incl. stops before the user's origin or after
    # their destination). Use it only if it actually has more stops —
    # /v2/journey returns 404 for some public NS-App keys, in which
    # case we keep the leg-derived list.
    leg_resolved = _resolve_stops(raw_stops, geo)
    journey_full = await coord.async_journey_stops(train_number)
    if len(journey_full) > len(leg_resolved):
        # Merge: take the journey list, but copy passed-flags from the
        # leg's stops where they overlap (leg has fresher actual
        # departure data because it came from /v3/trips with the
        # user's planning context).
        leg_passed_by_uic = {
            s.get("uicCode"): s.get("passed") for s in leg_resolved if s.get("uicCode")
        }
        for js in journey_full:
            uic = js.get("uicCode")
            if uic and uic in leg_passed_by_uic:
                js["passed"] = bool(leg_passed_by_uic[uic] or js.get("passed"))
        resolved = journey_full
    else:
        resolved = leg_resolved
    journey_stops = resolved

    # Live GPS position: NS's own vehicle feed first (one national
    # request, shared and cached), then ProRail's ArcGIS service, then
    # the station-based estimate. All three report real lat/lng, and the
    # first two add speed and heading.
    pos = await coord.async_fetch_train_position(train_number, anchor_iso)

    session_id = secrets.token_hex(6)

    _live_sessions(hass)[session_id] = {
        "train_number": train_number,
        "anchor": anchor_iso,
        "leg_points": [
            (s["lat"], s["lng"]) for s in resolved
            if s.get("lat") is not None and s.get("lng") is not None
        ],
    }
    _arm_cleanup(hass, session_id)

    connection.send_result(
        msg["id"],
        {
            "session_id": session_id,
            # Kept for API compatibility: the session no longer mirrors
            # itself into transient states (see the block comment above
            # the WS commands), so these are reported as empty.
            "train_entity_id": None,
            "stop_entity_ids": [],
            "stops": resolved,
            "journey_stops": journey_stops,
            "train_position": pos,
        },
    )


@websocket_api.websocket_command(
    {
        vol.Required("type"): "ns_reisadvies/track_train_poll",
        vol.Required("session_id"): str,
    }
)
@websocket_api.async_response
async def _ws_track_train_poll(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    sessions = _live_sessions(hass)
    sess = sessions.get(msg["session_id"])
    if not sess:
        connection.send_error(msg["id"], "unknown_session", "Session not found")
        return
    coord = _any_coordinator(hass)
    if coord is None:
        connection.send_error(msg["id"], "no_hub", "NS Reisadvies hub not loaded")
        return

    pos = await coord.async_fetch_train_position(
        sess["train_number"], sess.get("anchor"),
    )
    # Send the run along as well. Its times move while the modal is
    # open — a stop confirms its departure, a delay grows — and without
    # them the card would keep estimating from the picture it had when
    # the map was opened. The journey itself is cached, so this is at
    # most one extra request a minute however fast the map polls.
    journey = await coord.async_journey_stops(sess["train_number"])
    _arm_cleanup(hass, msg["session_id"])
    connection.send_result(
        msg["id"], {"train_position": pos, "journey_stops": journey},
    )


@websocket_api.websocket_command(
    {
        vol.Required("type"): "ns_reisadvies/track_train_stop",
        vol.Required("session_id"): str,
    }
)
@callback
def _ws_track_train_stop(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    _cleanup_session(hass, msg["session_id"])
    connection.send_result(msg["id"], {"ok": True})




@websocket_api.websocket_command(
    {
        vol.Required("type"): "ns_reisadvies/train_progress",
        vol.Required("train_number"): vol.Any(str, int),
    }
)
@websocket_api.async_response
async def _ws_train_progress(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Where one train is along its run, for the card's timeline.

    The card draws its line from the timetable, which says where a
    train is *meant* to be. This says where it actually is: the live
    position placed on the run as an index with a fraction, so a train
    running late does not colour a station it has not reached.

    Cheap to ask for: both the run and the national vehicle feed are
    cached and shared, so several open cards cost one request between
    them.
    """
    coord = _any_coordinator(hass)
    if coord is None:
        connection.send_error(msg["id"], "no_hub", "NS Reisadvies hub not loaded")
        return

    train_number = str(msg["train_number"])
    stops = await coord.async_journey_stops(train_number)
    position = await coord.async_fetch_vehicle_position(train_number)
    index = (
        position_along(stops, position.get("lat"), position.get("lng"))
        if position else None
    )
    connection.send_result(
        msg["id"],
        {
            "position_index": index,
            "position": position,
            "stops": [
                {"uicCode": stop["uicCode"], "name": stop["name"]}
                for stop in stops
            ],
        },
    )


@websocket_api.websocket_command({vol.Required("type"): "ns_reisadvies/stations"})
@callback
def _ws_stations(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """The station names the search card offers while you type.

    The list ships with the integration, so typing stays instant and
    costs NS nothing. It is the same list the config flow uses.
    """
    from .stations import STATIONS

    connection.send_result(msg["id"], {"stations": list(STATIONS)})


@websocket_api.websocket_command(
    {
        vol.Required("type"): "ns_reisadvies/search",
        vol.Required("from_station"): str,
        vol.Required("to_station"): str,
        vol.Optional("via"): vol.Any(str, None),
        vol.Optional("when"): vol.Any(str, None),
        vol.Optional("arrival", default=False): bool,
        vol.Optional("train_types", default=[]): [str],
    }
)
@websocket_api.async_response
async def _ws_search(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Look up a journey that is not one of the configured routes.

    Nothing is stored: no route, no favourite, no sensor. It answers
    the question and forgets it, which is what someone standing on a
    platform wants.
    """
    coord = _any_coordinator(hass)
    if coord is None:
        connection.send_error(msg["id"], "no_hub", "NS Reisadvies hub not loaded")
        return

    trips, problem = await coord.async_search_trips(
        msg["from_station"],
        msg["to_station"],
        via=msg.get("via") or None,
        when=msg.get("when") or None,
        arrival=bool(msg.get("arrival")),
        train_types=list(msg.get("train_types") or []),
    )
    connection.send_result(msg["id"], {"trips": trips, "problem": problem})


def _saved_or_error(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> SavedTrips | None:
    """The saved-trips store, or None after telling the caller the hub is not loaded."""
    runtime = _runtime(hass)
    saved = runtime.saved_trips if runtime is not None else None
    if saved is None:
        connection.send_error(msg["id"], "no_hub", "NS Reisadvies hub not loaded")
    return saved


def _saved_answer(saved: SavedTrips, user_id: str) -> dict[str, Any]:
    """What the search card gets: this user's saved trips, as the card draws them."""
    return {"trips": [record["trip"] for record in saved.records(user_id)]}


@websocket_api.websocket_command({vol.Required("type"): "ns_reisadvies/saved_trips"})
@websocket_api.async_response
async def _ws_saved_trips(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """The caller's saved trips, refreshed at NS when the held copy is stale.

    A trip that is over is forgotten here; one NS no longer answers for keeps its last copy.
    """
    saved = _saved_or_error(hass, connection, msg)
    if saved is None:
        return
    user_id = connection.user.id
    now = dt_util.utcnow()
    await saved.async_prune(now)
    stale = [r["ctx_recon"] for r in saved.records(user_id) if needs_refresh(r, now)]
    coord = _any_coordinator(hass)
    if stale and coord is not None:
        await saved.async_update(
            user_id, await coord.async_fetch_saved_trips(stale), now
        )
        # An arrival that moved up may have ended the trip.
        await saved.async_prune(now)
    connection.send_result(msg["id"], _saved_answer(saved, user_id))


@websocket_api.websocket_command(
    {
        vol.Required("type"): "ns_reisadvies/save_trip",
        vol.Required("ctx_recon"): str,
        vol.Required("trip"): dict,
    }
)
@websocket_api.async_response
async def _ws_save_trip(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Keep one search result for the caller until that trip has been made."""
    saved = _saved_or_error(hass, connection, msg)
    if saved is None:
        return
    user_id = connection.user.id
    problem = await saved.async_add(
        user_id, msg["ctx_recon"], msg["trip"], dt_util.utcnow()
    )
    connection.send_result(
        msg["id"], {**_saved_answer(saved, user_id), "problem": problem}
    )


@websocket_api.websocket_command(
    {
        vol.Required("type"): "ns_reisadvies/unsave_trip",
        vol.Required("ctx_recon"): str,
    }
)
@websocket_api.async_response
async def _ws_unsave_trip(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Forget one of the caller's saved trips."""
    saved = _saved_or_error(hass, connection, msg)
    if saved is None:
        return
    user_id = connection.user.id
    await saved.async_remove(user_id, msg["ctx_recon"])
    connection.send_result(msg["id"], _saved_answer(saved, user_id))


@websocket_api.websocket_command(
    {
        vol.Required("type"): "ns_reisadvies/disruptions",
        vol.Optional("types", default=[]): [str],
        vol.Optional("scope", default="all"): vol.In(["all", "routes", "stations"]),
        vol.Optional("stations", default=[]): [str],
        vol.Optional("language"): vol.Any(str, None),
    }
)
@websocket_api.async_response
async def _ws_disruptions(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """What NS says is wrong with the railway, for the card.

    ``scope`` decides how much of the country counts: everything,
    only what touches the routes this installation follows, or only
    the stations the card was given. A calamity has no stretch of its
    own and is national news, so it is never narrowed away.

    ``language`` is the language of the person looking at the card,
    which is not necessarily the installation's: NS writes these
    texts in Dutch and in English, so each gets its own.
    """
    coord = _any_coordinator(hass)
    if coord is None:
        connection.send_error(msg["id"], "no_hub", "NS Reisadvies hub not loaded")
        return

    items = of_types(
        await coord.async_fetch_disruptions(msg.get("language")),
        list(msg.get("types") or []),
    )
    scope = msg.get("scope") or "all"
    if scope == "routes":
        keys: set[str] = set()
        for entry in hass.config_entries.async_entries(DOMAIN):
            runtime = getattr(entry, "runtime_data", None)
            for route in getattr(runtime, "coordinators", {}).values():
                keys |= station_keys_of(route.data)
        items = affecting(items, keys)
    elif scope == "stations":
        wanted = {str(name).strip().casefold() for name in msg.get("stations") or []}
        wanted.discard("")
        if wanted:
            items = [
                item for item in items
                if item["type"] == "CALAMITY"
                or any(
                    station["name"].casefold() in wanted
                    or str(station["stationCode"]).casefold() in wanted
                    for station in item["stations"]
                )
            ]

    connection.send_result(msg["id"], {"disruptions": items})


def _backfill_entity_subentries(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Set config_subentry_id on existing entities by matching unique_id.

    Older sensors created before HA's subentry-aware async_add_entities
    (or added via legacy migration) end up with config_subentry_id=None
    even though they conceptually belong to a subentry. This function
    finds them by unique_id and links them to the matching subentry.
    """
    ent_reg = er.async_get(hass)
    # Build a unique_id -> subentry_id map for this hub's route subentries.
    uid_to_subentry: dict[str, str] = {}
    for sub_id, sub in (entry.subentries or {}).items():
        if sub.subentry_type != SUBENTRY_TYPE_ROUTE:
            continue
        from_st = sub.data.get(CONF_FROM_STATION)
        to_st = sub.data.get(CONF_TO_STATION)
        if not from_st or not to_st:
            continue
        uid_to_subentry[f"{from_st}_{to_st}".lower()] = sub_id

    for ent in er.async_entries_for_config_entry(ent_reg, entry.entry_id):
        if ent.config_subentry_id:
            continue
        target = uid_to_subentry.get(ent.unique_id)
        if not target:
            continue
        try:
            ent_reg.async_update_entity(
                ent.entity_id, config_subentry_id=target
            )
            _LOGGER.debug(
                "Linked %s (uid=%s) to subentry %s",
                ent.entity_id, ent.unique_id, target,
            )
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning(
                "Could not link %s to subentry %s: %s",
                ent.entity_id, target, err,
            )


async def _async_refresh_rail_cache(
    hass: HomeAssistant, coord: NSUpdateCoordinator, force: bool = False,
) -> None:
    """Download the full ProRail rail network if missing or > 7 days old.

    Stores it as plain GeoJSON next to the card.js so it can be served
    by the same static path. Roughly 5–10 MB on disk, browser-cacheable.
    """
    www_dir = hass.config.path("custom_components/ns_reisadvies/www")
    target = Path(www_dir) / RAIL_FILE
    if not force:
        try:
            target_exists = target.exists()
        except OSError:
            target_exists = False
        if target_exists:
            try:
                age = _time.time() - target.stat().st_mtime
            except OSError:  # pragma: no cover
                age = RAIL_MAX_AGE_SECONDS + 1
            if age < RAIL_MAX_AGE_SECONDS:
                return
    _LOGGER.info(
        "NS Reisadvies: refreshing rail cache (force=%s, target=%s)",
        force, target,
    )
    data = await coord.async_fetch_full_rail_network()
    if not data:
        _LOGGER.warning(
            "NS Reisadvies: rail-cache refresh aborted — ProRail returned no "
            "data. The live train map will fall back to straight-line "
            "rendering until the next refresh succeeds. Trigger a manual "
            "retry with the `ns_reisadvies.refresh_rail_cache` service.",
        )
        return

    def _write() -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        # Compact JSON to keep the file small; GeoJSON parsers are fine
        # with no whitespace.
        target.write_text(
            json.dumps(data, separators=(",", ":")), encoding="utf-8",
        )

    try:
        await hass.async_add_executor_job(_write)
        _LOGGER.info(
            "NS Reisadvies: rail.geojson cached (%d features)",
            len(data.get("features", [])),
        )
    except OSError as err:
        _LOGGER.warning("NS Reisadvies: could not write rail cache: %s", err)


async def _async_register_card_resource(hass: HomeAssistant, version: str) -> None:
    """Register the Lovelace card via add_extra_js_url and Lovelace resources."""
    url = f"{CARD_URL}?v={version}"
    try:
        add_extra_js_url(hass, url)
    except Exception as err:  # noqa: BLE001
        _LOGGER.debug("add_extra_js_url failed: %s", err)

    try:
        lov_data = hass.data.get(lovelace.DOMAIN)
        if lov_data is None:
            return
        resources = getattr(lov_data, "resources", None)
        if resources is None and isinstance(lov_data, dict):
            resources = lov_data.get("resources")
        if resources is None:
            return
        if not resources.loaded:
            await resources.async_load()

        existing = next(
            (r for r in resources.async_items() if (r.get("url") or "").split("?")[0] == CARD_URL),
            None,
        )
        if existing:
            if existing.get("url") != url:
                await resources.async_update_item(
                    existing["id"], {"url": url, "res_type": existing.get("type", "module")}
                )
        else:
            await resources.async_create_item({"url": url, "res_type": "module"})
    except Exception as err:  # noqa: BLE001
        _LOGGER.warning(
            "Could not auto-register Lovelace resource (you may need to add %s manually): %s",
            url, err,
        )


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload the hub when global options change."""
    await hass.config_entries.async_reload(entry.entry_id)


async def _async_register_static_paths(hass: HomeAssistant) -> None:
    """One-shot per HA: register the /ns_reisadvies static path + Lovelace card.

    Extracted from async_setup_entry so the body is independently testable
    without booting the full HA http stack.
    """
    if hass.data[DOMAIN].get("static_paths_registered"):
        return
    path = hass.config.path("custom_components/ns_reisadvies/www")
    if not os.path.isdir(path):
        return
    await hass.http.async_register_static_paths([
        StaticPathConfig(
            url_path="/ns_reisadvies",
            path=path,
            cache_headers=False,
        )
    ])
    hass.data[DOMAIN]["static_paths_registered"] = True

    try:
        integration = await async_get_integration(hass, DOMAIN)
        version = str(integration.version or "0")
    except Exception:  # noqa: BLE001
        version = "0"
    await _async_register_card_resource(hass, version)
    hass.data[DOMAIN]["card_url_registered"] = True


async def async_unload_entry(hass: HomeAssistant, entry: NSConfigEntry) -> bool:
    """Unload the hub.

    HA clears ``entry.runtime_data`` automatically once the unload
    completes, and every timer this entry started is registered through
    ``entry.async_on_unload`` (coordinator focus ticks, the rail-cache
    schedule, favourite tracking), so the unload is
    complete without further work here. The hub-wide registrations that
    were registered for the lifetime of the HA process — WebSocket
    commands, the static path and the Lovelace resource — are
    deliberately kept: ``websocket_api.async_register_command`` rejects
    duplicates, so tearing them down would make the next setup fail.
    """
    unload_ok: bool = await hass.config_entries.async_unload_platforms(
        entry, PLATFORMS,
    )
    if not unload_ok:
        return False

    # Close any live train-map sessions: cancel their auto-cleanup
    # timers and drop them from the session map before runtime_data
    # goes away.
    runtime = getattr(entry, "runtime_data", None)
    if runtime is not None:
        for session_id in list(runtime.live_sessions):
            _cleanup_session(hass, session_id)

    # The train-level caches (vehicle positions, journeys, disruptions,
    # ArcGIS circuit breaker) are shared by
    # every route in the install, but they must not outlive the entry:
    # dropping the bucket here makes the next setup fetch fresh data
    # instead of serving a stale cache for the remainder of its TTL.
    hass.data.get(DOMAIN, {}).pop("shared_cache", None)
    return unload_ok


async def async_remove_entry(hass: HomeAssistant, entry: NSConfigEntry) -> None:
    """Removing the integration also removes the trips its users had saved."""
    await SavedTrips(hass).async_remove_store()
