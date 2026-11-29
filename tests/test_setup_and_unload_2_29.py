"""The refresh action lives in async_setup; unload tidies up after itself (v2.29.0)."""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError

from custom_components.ns_reisadvies import async_setup, async_unload_entry
from custom_components.ns_reisadvies.const import DOMAIN


async def test_refresh_action_exists_without_a_loaded_hub(hass: HomeAssistant) -> None:
    """Registered at integration start; with no route loaded it says so."""
    assert await async_setup(hass, {}) is True
    assert hass.services.has_service(DOMAIN, "refresh_rail_cache")

    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(DOMAIN, "refresh_rail_cache", blocking=True)
    assert err.value.translation_key == "no_route_loaded"


async def test_refresh_action_forces_a_rebuild_with_a_loaded_route(
    hass: HomeAssistant,
) -> None:
    coord = MagicMock()
    with (
        patch("custom_components.ns_reisadvies._any_coordinator", return_value=coord),
        patch(
            "custom_components.ns_reisadvies._async_refresh_rail_cache",
            new=AsyncMock(),
        ) as refresh,
    ):
        assert await async_setup(hass, {}) is True
        await hass.services.async_call(DOMAIN, "refresh_rail_cache", blocking=True)
    refresh.assert_awaited_once_with(hass, coord, force=True)


def _entry_with_session() -> tuple[MagicMock, MagicMock]:
    cancel = MagicMock()
    entry = MagicMock()
    entry.runtime_data.live_sessions = {"sid": {"cleanup": cancel}}
    return entry, cancel


async def test_unload_closes_sessions_and_drops_the_shared_cache(
    hass: HomeAssistant,
) -> None:
    entry, cancel = _entry_with_session()
    hass.data[DOMAIN] = {"shared_cache": {"_vehicles": {}}, "_ws_registered": True}
    with (
        patch.object(
            hass.config_entries, "async_unload_platforms", new=AsyncMock(return_value=True)
        ),
        patch.object(hass.config_entries, "async_entries", return_value=[entry]),
    ):
        assert await async_unload_entry(hass, entry) is True

    cancel.assert_called_once()
    assert entry.runtime_data.live_sessions == {}
    # Caches go; the process-lifetime registrations stay.
    assert hass.data[DOMAIN] == {"_ws_registered": True}


async def test_failed_unload_leaves_sessions_and_cache_alone(hass: HomeAssistant) -> None:
    entry, cancel = _entry_with_session()
    hass.data[DOMAIN] = {"shared_cache": {"_vehicles": {}}}
    with patch.object(
        hass.config_entries, "async_unload_platforms", new=AsyncMock(return_value=False)
    ):
        assert await async_unload_entry(hass, entry) is False

    cancel.assert_not_called()
    assert "sid" in entry.runtime_data.live_sessions
    assert "shared_cache" in hass.data[DOMAIN]
