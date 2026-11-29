"""Favourites are stored per route; named routes stop sharing a file (v2.29.0)."""
from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant

from custom_components.ns_reisadvies.const import STORAGE_KEY, STORAGE_VERSION
from custom_components.ns_reisadvies.coordinator import (
    NSUpdateCoordinator,
    _favourites_store_key,
)

LEGACY = f"{STORAGE_KEY}_Hilversum_Duivendrecht"


def _coord(hass: HomeAssistant, route_name: str = "") -> NSUpdateCoordinator:
    return NSUpdateCoordinator(
        hass,
        api_key="test-key",
        from_station="Hilversum",
        to_station="Duivendrecht",
        route_name=route_name,
    )


def _stored(trips: dict[str, float]) -> dict[str, Any]:
    return {"version": STORAGE_VERSION, "minor_version": 1, "key": "", "data": {"trips": trips}}


def test_store_key_keeps_the_old_form_for_unnamed_routes() -> None:
    assert _favourites_store_key("Hilversum", "Duivendrecht", "") == LEGACY
    assert _favourites_store_key("Hilversum", "Duivendrecht", "   ") == LEGACY
    assert _favourites_store_key("Hilversum", "Duivendrecht", "Werk") == f"{LEGACY}_Werk"
    # Path separators and other punctuation never reach the file name.
    assert _favourites_store_key("Hilversum", "Duivendrecht", "../werk/") == f"{LEGACY}_werk"


async def test_two_named_routes_on_one_pair_keep_their_own_favourites(
    hass: HomeAssistant, hass_storage: dict[str, Any]
) -> None:
    out = _coord(hass, "Naar het werk")
    back = _coord(hass, "Terug")
    await out.async_load_tracked()
    await back.async_load_tracked()

    out.tracked_trips["ctx-out"] = 1.0
    await out._async_save_tracked()
    await hass.async_block_till_done()

    fresh_back = _coord(hass, "Terug")
    await fresh_back.async_load_tracked()
    assert fresh_back.tracked_trips == {}
    assert hass_storage[f"{LEGACY}_Naar het werk"]["data"]["trips"] == {"ctx-out": 1.0}


async def test_named_route_inherits_the_favourites_of_the_old_shared_file(
    hass: HomeAssistant, hass_storage: dict[str, Any]
) -> None:
    hass_storage[LEGACY] = _stored({"ctx-old": 5.0})

    coord = _coord(hass, "Werk")
    await coord.async_load_tracked()
    await hass.async_block_till_done()

    assert coord.tracked_trips == {"ctx-old": 5.0}
    assert hass_storage[f"{LEGACY}_Werk"]["data"]["trips"] == {"ctx-old": 5.0}
    # The old file stays for an unnamed route on the same pair.
    assert hass_storage[LEGACY]["data"]["trips"] == {"ctx-old": 5.0}


async def test_route_file_wins_over_the_old_shared_file(
    hass: HomeAssistant, hass_storage: dict[str, Any]
) -> None:
    hass_storage[LEGACY] = _stored({"ctx-old": 5.0})
    hass_storage[f"{LEGACY}_Werk"] = _stored({"ctx-own": 7.0})

    coord = _coord(hass, "Werk")
    await coord.async_load_tracked()

    assert coord.tracked_trips == {"ctx-own": 7.0}


async def test_named_route_without_any_file_starts_empty(
    hass: HomeAssistant, hass_storage: dict[str, Any]
) -> None:
    coord = _coord(hass, "Werk")
    await coord.async_load_tracked()
    await hass.async_block_till_done()

    assert coord.tracked_trips == {}
    assert f"{LEGACY}_Werk" not in hass_storage
