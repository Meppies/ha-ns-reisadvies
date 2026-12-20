"""Runtime data types for the NS Reisadvies integration.

Holds the shape of ``ConfigEntry.runtime_data`` (Platinum quality-scale
rule ``runtime-data``: integration runtime state lives on the entry,
not in ``hass.data[DOMAIN][entry_id]``).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import ConfigEntry

if TYPE_CHECKING:
    from .coordinator import NSUpdateCoordinator
    from .saved_trips import SavedTrips


@dataclass
class NSRuntimeData:
    """Per-entry runtime state for the NS Reisadvies hub.

    The integration declares ``single_config_entry: true`` so this is
    effectively a per-Home-Assistant singleton, but it remains tied to
    the config entry's lifecycle (so a reload / unload tears it all
    down cleanly).
    """

    # One DataUpdateCoordinator per route subentry.
    coordinators: dict[str, NSUpdateCoordinator] = field(default_factory=dict)

    # Hub-wide flags — these come from ``ConfigEntry.options`` and
    # influence sensor extra_state_attributes / WS handlers.
    live_train_map_enabled: bool = False
    live_map_refresh_seconds: int = 10

    # v2.18.0: favourite tracking. Mirrored here so the device_tracker
    # platform and diagnostics can see the hub-wide setting without
    # re-reading ConfigEntry.options.
    track_favourites_enabled: bool = False
    favourite_track_seconds: int = 30

    # /v2/stations response, cached per-HA-boot. {code: {name, lat, lng}}
    stations_geo: dict[str, dict[str, Any]] | None = None

    # v2.32.0: trips saved from the search card, per user.
    saved_trips: SavedTrips | None = None

    # Active live-train-map WebSocket sessions. Keyed by session_id.
    live_sessions: dict[str, dict[str, Any]] = field(default_factory=dict)


# Aliased ConfigEntry that exposes ``runtime_data`` typed as
# ``NSRuntimeData``. HA's ConfigEntry is generic; integrations type their
# runtime_data via an alias for full mypy support.
type NSConfigEntry = ConfigEntry[NSRuntimeData]
