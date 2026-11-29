"""Cover sensor.async_setup_entry by direct invocation with mocked hass/entry."""
from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from custom_components.ns_reisadvies.const import (
    CONF_FROM_STATION,
    CONF_TO_STATION,
    SUBENTRY_TYPE_ROUTE,
)
from custom_components.ns_reisadvies.sensor import async_setup_entry


async def test_sensor_setup_without_runtime_sets_up_empty():
    """Never ConfigEntryNotReady: a forwarded platform raising it is not retried."""
    hass = MagicMock(); entry = MagicMock(); entry.runtime_data = None
    add_entities = MagicMock()
    assert await async_setup_entry(hass, entry, add_entities) is True
    add_entities.assert_not_called()


async def test_sensor_setup_tolerates_a_route_less_hub():
    """A hub with zero routes sets up empty instead of retry-looping."""
    hass = MagicMock()
    runtime = MagicMock(); runtime.coordinators = {}
    entry = MagicMock(); entry.runtime_data = runtime
    add_entities = MagicMock()
    assert await async_setup_entry(hass, entry, add_entities) is True
    add_entities.assert_not_called()


async def test_sensor_setup_skips_non_route_subentries():
    hass = MagicMock()
    coord = MagicMock()
    runtime = MagicMock(); runtime.coordinators = {"sub": coord}
    sub = MagicMock(); sub.subentry_type = "OTHER"
    entry = MagicMock(); entry.runtime_data = runtime
    entry.subentries = {"sub": sub}
    add_entities = MagicMock()
    # entity_platform.async_get_current_platform is called for service registration
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(
            "custom_components.ns_reisadvies.sensor.entity_platform.async_get_current_platform",
            lambda: MagicMock(),
        )
        result = await async_setup_entry(hass, entry, add_entities)
    assert result is True
    # No route subentries, so no route sensors — only the hub's own
    # national disruption sensor, which belongs to no route.
    assert add_entities.call_count == 1
    assert "config_subentry_id" not in add_entities.call_args.kwargs


async def test_sensor_setup_skips_subentry_without_coord():
    hass = MagicMock()
    runtime = MagicMock(); runtime.coordinators = {"other": MagicMock()}
    sub = MagicMock(); sub.subentry_type = SUBENTRY_TYPE_ROUTE
    sub.data = {CONF_FROM_STATION: "Hilversum", CONF_TO_STATION: "Duivendrecht"}
    entry = MagicMock(); entry.runtime_data = runtime
    entry.subentries = {"sub": sub}  # subentry_id 'sub' but coord under 'other'
    add_entities = MagicMock()
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(
            "custom_components.ns_reisadvies.sensor.entity_platform.async_get_current_platform",
            lambda: MagicMock(),
        )
        result = await async_setup_entry(hass, entry, add_entities)
    assert result is True
    assert add_entities.call_count == 1  # the national sensor only
    assert "config_subentry_id" not in add_entities.call_args.kwargs


async def test_sensor_setup_happy_path_creates_sensor():
    hass = MagicMock()
    coord = MagicMock(); coord.minutes_to_station = 0; coord.fetch_composition = False
    runtime = MagicMock(); runtime.coordinators = {"sub1": coord}
    sub = MagicMock(); sub.subentry_type = SUBENTRY_TYPE_ROUTE
    sub.data = {CONF_FROM_STATION: "Hilversum", CONF_TO_STATION: "Duivendrecht"}
    entry = MagicMock(); entry.runtime_data = runtime
    entry.subentries = {"sub1": sub}
    add_entities = MagicMock()
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(
            "custom_components.ns_reisadvies.sensor.entity_platform.async_get_current_platform",
            lambda: MagicMock(),
        )
        result = await async_setup_entry(hass, entry, add_entities)
    assert result is True
    # The route's four sensors, then the hub's national one.
    assert add_entities.call_count == 2
    args, kwargs = add_entities.call_args_list[0]
    assert kwargs.get("config_subentry_id") == "sub1"
    # Trips, delay, next train, disruptions — then (v2.28.0) the
    # disruption details and the focus-trip sensors.
    assert [type(e).__name__ for e in args[0][:4]] == [
        "NSReisadviesSensor", "NSReisadviesDelaySensor",
        "NSReisadviesNextTrainSensor", "NSReisadviesRouteDisruptionSensor",
    ]
    assert len(args[0]) > 4
    assert "config_subentry_id" not in add_entities.call_args_list[1].kwargs


async def test_sensor_setup_with_route_name_uses_name_slug():
    """v2.15.0: when subentry.data has CONF_ROUTE_NAME, the sensor's
    suggested_object_id is derived from that name (e.g. "ns_werk")
    rather than from the station pair."""
    from custom_components.ns_reisadvies.const import CONF_ROUTE_NAME
    hass = MagicMock()
    coord = MagicMock(); coord.minutes_to_station = 0; coord.fetch_composition = False
    runtime = MagicMock(); runtime.coordinators = {"sub1": coord}
    sub = MagicMock(); sub.subentry_type = SUBENTRY_TYPE_ROUTE
    sub.data = {
        CONF_FROM_STATION: "Hilversum",
        CONF_TO_STATION: "Duivendrecht",
        CONF_ROUTE_NAME: "Werk",
    }
    entry = MagicMock(); entry.runtime_data = runtime
    entry.subentries = {"sub1": sub}
    captured: dict = {}
    def add(sensors, **kwargs):
        # The route's own call; the national sensor comes without one.
        if kwargs.get("config_subentry_id"):
            captured["sensors"] = list(sensors)
    add_entities = MagicMock(side_effect=add)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(
            "custom_components.ns_reisadvies.sensor.entity_platform.async_get_current_platform",
            lambda: MagicMock(),
        )
        result = await async_setup_entry(hass, entry, add_entities)
    assert result is True
    sensor = captured["sensors"][0]
    assert sensor._attr_unique_id == "hilversum_duivendrecht_werk"
    assert sensor._attr_suggested_object_id == "ns_werk"
    assert sensor._attr_device_info["name"] == "Werk"


async def test_sensor_setup_falls_back_on_typeerror():
    """Old HA without config_subentry_id support -> TypeError -> fallback call."""
    hass = MagicMock()
    coord = MagicMock(); coord.minutes_to_station = 0; coord.fetch_composition = False
    runtime = MagicMock(); runtime.coordinators = {"sub1": coord}
    sub = MagicMock(); sub.subentry_type = SUBENTRY_TYPE_ROUTE
    sub.data = {CONF_FROM_STATION: "Hilversum", CONF_TO_STATION: "Duivendrecht"}
    entry = MagicMock(); entry.runtime_data = runtime
    entry.subentries = {"sub1": sub}
    # First call raises TypeError, second call (fallback without kwarg) succeeds
    call_count = {"n": 0}
    def add(*args, **kwargs):
        call_count["n"] += 1
        if "config_subentry_id" in kwargs:
            raise TypeError("old HA")
    add_entities = MagicMock(side_effect=add)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(
            "custom_components.ns_reisadvies.sensor.entity_platform.async_get_current_platform",
            lambda: MagicMock(),
        )
        result = await async_setup_entry(hass, entry, add_entities)
    assert result is True
    # Route call raised, fallback succeeded, then the national sensor.
    assert call_count["n"] == 3
