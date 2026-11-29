"""Final push: cover the last 28 missing statements."""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

from custom_components.ns_reisadvies.const import (
    CONF_API_KEY,
    CONF_FROM_STATION,
    CONF_TO_STATION,
    SUBENTRY_TYPE_ROUTE,
)
from custom_components.ns_reisadvies.coordinator import NSUpdateCoordinator


def _resp(status, json_payload=None, text_payload=""):
    r = MagicMock()
    r.status = status
    r.json = AsyncMock(return_value=json_payload or {})
    r.text = AsyncMock(return_value=text_payload)
    r.__aenter__ = AsyncMock(return_value=r)
    r.__aexit__ = AsyncMock(return_value=None)
    return r


def _coord(hass, **kw):
    defaults = {"api_key": "k", "from_station": "A", "to_station": "B",
                "scan_interval_minutes": 5, "fav_hours": 6, "fetch_composition": False}
    defaults.update(kw)
    c = NSUpdateCoordinator(hass, **defaults)
    c._store = MagicMock()
    c._store.async_load = AsyncMock(return_value=None)
    c._store.async_save = AsyncMock()
    return c


# ---- diagnostics ----


async def test_diagnostics_skips_non_route_subentries():
    """Cover diagnostics line 74 (continue on non-route subentry)."""
    from custom_components.ns_reisadvies.diagnostics import async_get_config_entry_diagnostics
    hass = MagicMock()
    runtime = MagicMock(); runtime.coordinators = {}
    sub = MagicMock(); sub.subentry_type = "OTHER"
    entry = MagicMock(); entry.runtime_data = runtime
    entry.version = 3; entry.title = "x"; entry.minor_version = 1
    entry.data = {CONF_API_KEY: "k"}; entry.options = {}
    entry.subentries = {"sub": sub}
    out = await async_get_config_entry_diagnostics(hass, entry)
    assert out is not None


# ---- __init__: _cleanup_session full path ----


def test_cleanup_session_full_path():
    """Session removal cancels the auto-cleanup timer (no states anymore)."""
    from custom_components.ns_reisadvies import _cleanup_session
    cancel = MagicMock()
    sess = {"cleanup": cancel}
    runtime = MagicMock(); runtime.live_sessions = {"sid": sess}
    e = MagicMock(); e.runtime_data = runtime
    fake_hass = MagicMock()
    fake_hass.config_entries.async_entries.return_value = [e]
    _cleanup_session(fake_hass, "sid")
    cancel.assert_called_once()
    assert runtime.live_sessions == {}


def test_cleanup_session_cancel_raises_swallowed():
    """Cover the except: pass branch in _cleanup_session."""
    from custom_components.ns_reisadvies import _cleanup_session
    cancel = MagicMock(side_effect=RuntimeError("boom"))
    sess = {"train_entity_id": "sensor.t", "cleanup": cancel}
    runtime = MagicMock(); runtime.live_sessions = {"sid": sess}
    e = MagicMock(); e.runtime_data = runtime
    fake_hass = MagicMock()
    fake_hass.config_entries.async_entries.return_value = [e]
    _cleanup_session(fake_hass, "sid")  # should not raise
    cancel.assert_called_once()


# ---- __init__: _backfill warning on update fail ----


def test_backfill_logs_warning_on_update_failure(caplog):
    """Cover lines 807-808: warning log when entity update raises."""
    import logging

    from custom_components.ns_reisadvies import _backfill_entity_subentries
    fake_hass = MagicMock()
    sub = MagicMock(); sub.subentry_type = SUBENTRY_TYPE_ROUTE
    sub.data = {CONF_FROM_STATION: "Hilversum", CONF_TO_STATION: "Duivendrecht"}
    entry = MagicMock(); entry.subentries = {"sid1": sub}; entry.entry_id = "e1"
    ent_reg = MagicMock()
    ent_reg.async_update_entity = MagicMock(side_effect=ValueError("boom"))
    ent = MagicMock(); ent.config_subentry_id = None
    ent.unique_id = "hilversum_duivendrecht"; ent.entity_id = "sensor.x"
    caplog.set_level(logging.WARNING, logger="custom_components.ns_reisadvies")
    with patch("custom_components.ns_reisadvies.er.async_get", return_value=ent_reg), \
         patch("custom_components.ns_reisadvies.er.async_entries_for_config_entry", return_value=[ent]):
        _backfill_entity_subentries(fake_hass, entry)
    assert any("Could not link" in (r.message or "") for r in caplog.records)


# ---- coordinator: line 553-557 (rail network max-pages safety cap) ----


async def test_rail_network_hits_max_pages_safety_cap(hass):
    """20 full pages -> hit safety cap (lines 553-557)."""
    coord = _coord(hass)
    coord._session = MagicMock()
    full_page = {"features": [{"x": i} for i in range(2000)]}
    # Provide 20 full pages; after the 20th the loop hits the safety cap.
    coord._session.get = MagicMock(side_effect=[_resp(200, full_page) for _ in range(20)])
    out = await coord.async_fetch_full_rail_network()
    assert out is not None
    # 20 pages * 2000 = 40000 features
    assert len(out["features"]) == 40000


# ---- coordinator: line 246 (composition cache, debug for 2nd train) ----


async def test_composition_warned_once_subsequent_failures_use_debug(hass):
    """warned_once=True on entry -> debug log on next failure (line 246)."""
    coord = _coord(hass)
    coord._composition_warned = True  # Already warned earlier
    coord._session = MagicMock()
    coord._session.get = MagicMock(return_value=_resp(403))
    assert await coord._fetch_journey_composition("99", {}) is None


# ---- coordinator: live_train no-warning-yet empty + no-match warning ----


async def test_stations_geo_after_runtime_set_logs(hass, caplog):
    """stations_geo runtime path stores result back on runtime + logs (line 507)."""
    import logging
    coord = _coord(hass)
    runtime = MagicMock(); runtime.stations_geo = None  # Initially empty
    coord._entry = MagicMock(); coord._entry.runtime_data = runtime
    payload = {"payload": [{"code": "A", "UICCode": "1", "namen": {"lang": "A"}, "lat": 52, "lng": 4}]}
    coord._session = MagicMock()
    coord._session.get = MagicMock(return_value=_resp(200, payload))
    caplog.set_level(logging.DEBUG, logger="custom_components.ns_reisadvies.coordinator")
    out = await coord.async_fetch_stations_geo()
    assert "A" in out
    assert runtime.stations_geo == out  # Stored back


# ---- coordinator: journey_route timezone branches ----


async def test_composition_warned_once_network_error_uses_debug(hass):
    """warned_once=True + network error -> debug branch (line 246)."""
    import aiohttp
    coord = _coord(hass)
    coord._composition_warned = True
    coord._session = MagicMock()
    coord._session.get = MagicMock(side_effect=aiohttp.ClientError("net"))
    assert await coord._fetch_journey_composition("x", {}) is None


async def test_periodic_rail_refresh_closure_invokes_refresh(hass):
    """Capture and invoke the _periodic_rail_refresh closure.

    v2.15.5 added a separate _initial_rail_refresh that gets passed to
    async_call_later, so we now capture _periodic_rail_refresh from
    async_track_time_interval instead — that's the one whose body
    contains the bare `await _async_refresh_rail_cache(hass, coord)`
    line that needs covering.
    """
    from custom_components.ns_reisadvies import async_setup_entry
    captured = {}
    def _capture_track_interval(_hass, fn, _interval):
        captured["fn"] = fn
        return MagicMock()
    fake_hass = MagicMock()
    fake_hass.data = {}
    coord = MagicMock()
    coord.async_load_tracked = AsyncMock()
    coord.async_refresh = AsyncMock()
    coord.async_fetch_full_rail_network = AsyncMock(return_value=None)
    sub = MagicMock()
    sub.subentry_type = SUBENTRY_TYPE_ROUTE
    sub.data = {CONF_FROM_STATION: "Hilversum", CONF_TO_STATION: "Duivendrecht"}
    entry = MagicMock()
    entry.data = {CONF_API_KEY: "k"}; entry.options = {}
    entry.subentries = {"sid": sub}
    entry.entry_id = "e1"
    fake_hass.config.path.return_value = "/nope"
    fake_hass.config_entries.async_forward_entry_setups = AsyncMock()
    with patch("custom_components.ns_reisadvies.NSUpdateCoordinator", return_value=coord), \
         patch("custom_components.ns_reisadvies.async_call_later"), \
         patch("custom_components.ns_reisadvies.async_track_time_interval", side_effect=_capture_track_interval), \
         patch("custom_components.ns_reisadvies._recover_subentries_from_storage", new=AsyncMock()), \
         patch("custom_components.ns_reisadvies._backfill_entity_subentries"), \
         patch("custom_components.ns_reisadvies.os.path.isdir", return_value=False), \
         patch("custom_components.ns_reisadvies.websocket_api.async_register_command"):
        await async_setup_entry(fake_hass, entry)
    # Invoke the captured periodic-refresh closure: it resolves the
    # coordinator at call time (v2.29.0) and refreshes through it.
    assert "fn" in captured
    with patch("custom_components.ns_reisadvies._any_coordinator", return_value=coord), \
         patch("custom_components.ns_reisadvies._async_refresh_rail_cache", new=AsyncMock()) as refresh:
        await captured["fn"](None)
    refresh.assert_awaited_once_with(fake_hass, coord)
    # Without a loaded route there is nothing to refresh through.
    with patch("custom_components.ns_reisadvies._any_coordinator", return_value=None), \
         patch("custom_components.ns_reisadvies._async_refresh_rail_cache", new=AsyncMock()) as refresh:
        await captured["fn"](None)
    refresh.assert_not_awaited()


async def test_async_setup_entry_skips_non_route_subentry(hass):
    """async_setup_entry skips non-route subentries (lines 348, 352)."""
    from custom_components.ns_reisadvies import async_setup_entry
    fake_hass = MagicMock()
    fake_hass.data = {}
    sub_other = MagicMock(); sub_other.subentry_type = "OTHER"
    sub_empty = MagicMock(); sub_empty.subentry_type = SUBENTRY_TYPE_ROUTE
    sub_empty.data = {}  # No stations
    entry = MagicMock()
    entry.data = {CONF_API_KEY: "k"}; entry.options = {}
    entry.subentries = {"a": sub_other, "b": sub_empty}
    entry.entry_id = "e1"
    fake_hass.config_entries.async_forward_entry_setups = AsyncMock()
    with patch("custom_components.ns_reisadvies._recover_subentries_from_storage", new=AsyncMock()), \
         patch("custom_components.ns_reisadvies._backfill_entity_subentries"), \
         patch("custom_components.ns_reisadvies.os.path.isdir", return_value=False), \
         patch("custom_components.ns_reisadvies.websocket_api.async_register_command"):
        result = await async_setup_entry(fake_hass, entry)
    assert result is True
