"""Tests for setup, polling and the entities."""

from __future__ import annotations

from collections.abc import Callable
from copy import deepcopy
from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr, entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.spectre_gps import async_remove_config_entry_device
from custom_components.spectre_gps.const import (
    CONF_EXCLUDED,
    CONF_INCLUDED,
    CONF_SCAN_INTERVAL_SECONDS,
    DOMAIN,
)
from custom_components.spectre_gps.diagnostics import async_get_config_entry_diagnostics

from .conftest import API_KEY, api_error

type Poll = Callable[..., Any]


@pytest.fixture
def poll(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> Poll:
    """Return a function that moves time on and lets the poll happen."""

    async def move(seconds: float = 61) -> None:
        freezer.tick(seconds)
        async_fire_time_changed(hass)
        await hass.async_block_till_done(wait_background_tasks=True)

    return move


def state(hass: HomeAssistant, entity_id: str) -> str:
    """Return an entity's state, which must exist."""
    found = hass.states.get(entity_id)
    assert found is not None, entity_id
    return found.state


async def test_entities(hass: HomeAssistant, setup_entry: MockConfigEntry) -> None:
    """A vehicle gets a tracker and its readings."""
    tracker = hass.states.get("device_tracker.ute")
    assert tracker is not None
    assert tracker.state == "not_home"
    assert tracker.attributes["latitude"] == -36.8485
    assert tracker.attributes["longitude"] == 174.7633
    assert tracker.attributes["source_type"] == "gps"
    assert tracker.attributes["registration"] == "ABC123"
    assert tracker.attributes["icon"] == "mdi:truck"

    assert {
        s.entity_id: s.state for s in hass.states.async_all(("sensor", "binary_sensor"))
    } == {
        "binary_sensor.ute_ignition": "on",
        "sensor.ute_speed": "42",
        "sensor.ute_odometer": "110500",
        "sensor.ute_fuel_level": "60",
        "sensor.ute_supply_voltage": "13.9",
        "sensor.ute_driver": "Sam Driver",
        "sensor.ute_wof_expiry": "2027-03-01",
        "sensor.ute_registration_expiry": "2027-04-02",
        "sensor.ute_next_service": "2027-05-03",
        "sensor.ute_next_service_odometer": "120000",
        "sensor.ute_ruc_remaining": "4600",
        "sensor.ute_last_gps_fix": "2026-12-19T00:00:00+00:00",
    }


async def test_disabled_by_default(
    hass: HomeAssistant, setup_entry: MockConfigEntry
) -> None:
    """The niche readings are there to switch on."""
    registry = er.async_get(hass)
    disabled = {
        e.entity_id
        for e in er.async_entries_for_config_entry(registry, setup_entry.entry_id)
        if e.disabled_by
    }
    assert disabled == {
        "binary_sensor.ute_tracker_connection",
        "sensor.ute_heading",
        "sensor.ute_ruc_licence_end",
        "sensor.ute_ruc_meter",
        "sensor.ute_speed_limit",
        "sensor.ute_tracker_battery_voltage",
    }


async def test_asset_without_position(
    hass: HomeAssistant, setup_entry: MockConfigEntry
) -> None:
    """Nothing is invented for an asset that has not reported."""
    assert state(hass, "device_tracker.trailer") == STATE_UNKNOWN
    assert not [
        s for s in hass.states.async_all("sensor") if s.entity_id.startswith("sensor.t")
    ]


async def test_zone(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    mock_api: Callable[..., None],
    assets: list[dict[str, Any]],
    poll: Poll,
) -> None:
    """The tracker follows the vehicle into a zone."""
    hass.config.latitude, hass.config.longitude = -37.0, 175.0
    hass.states.async_set(
        "zone.home", "0", {"latitude": -37.0, "longitude": 175.0, "radius": 100}
    )
    assets[0]["latest_position"] |= {"latitude": -37.0, "longitude": 175.0}
    mock_api(assets)
    await poll()
    assert state(hass, "device_tracker.ute") == "home"


async def test_polls_once_a_minute(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    aioclient_mock: AiohttpClientMocker,
    poll: Poll,
) -> None:
    """One request covers the fleet, every 60 s."""
    assert aioclient_mock.call_count == 1
    await poll(30)
    assert aioclient_mock.call_count == 1
    await poll(31)
    assert aioclient_mock.call_count == 2


async def test_parked_vehicle_records_nothing(
    hass: HomeAssistant, setup_entry: MockConfigEntry, poll: Poll
) -> None:
    """An unchanged position does not add a row to the history every minute."""
    changes: list[str] = []

    @callback
    def note(event: Event[Any]) -> None:
        changes.append(event.data["entity_id"])

    hass.bus.async_listen("state_changed", note)
    await poll()
    assert changes == []


async def test_new_asset_and_reading_appear(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    mock_api: Callable[..., None],
    assets: list[dict[str, Any]],
    poll: Poll,
) -> None:
    """No restart is needed for a new vehicle or a first reading."""
    boat = deepcopy(assets[0]) | {"id": "cboat", "name": "Boat"}
    assets[1]["latest_position"] = {"latitude": 1, "longitude": 1, "power_v": 12.1}
    mock_api([*assets, boat])
    await poll()
    assert state(hass, "sensor.boat_speed") == "42"
    assert state(hass, "sensor.trailer_supply_voltage") == "12.1"


async def test_missing_reading_survives_reload(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    mock_api: Callable[..., None],
    assets: list[dict[str, Any]],
) -> None:
    """A reading missing at startup is unknown, not gone."""
    del assets[0]["latest_position"]["power_v"]
    mock_api(assets)
    await hass.config_entries.async_reload(setup_entry.entry_id)
    await hass.async_block_till_done()
    assert state(hass, "sensor.ute_supply_voltage") == STATE_UNKNOWN


async def test_asset_gone_and_back(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    mock_api: Callable[..., None],
    assets: list[dict[str, Any]],
    poll: Poll,
) -> None:
    """A vehicle without a tracker keeps its entities until it has one again."""
    mock_api(assets[1:])
    await poll()
    assert state(hass, "device_tracker.ute") == STATE_UNAVAILABLE
    mock_api(assets)
    await poll()
    assert state(hass, "device_tracker.ute") == "not_home"


@pytest.mark.parametrize(
    "options",
    [{}, {CONF_INCLUDED: ["cute0001", "ctrailer1"]}, {CONF_EXCLUDED: ["cother"]}],
)
async def test_asset_gone_at_startup_is_not_removed(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    mock_api: Callable[..., None],
    assets: list[dict[str, Any]],
    options: dict[str, Any],
) -> None:
    """Only an unticked vehicle is removed, not one that is missing for now."""
    hass.config_entries.async_update_entry(setup_entry, options=options)
    mock_api(assets[1:])
    await hass.config_entries.async_reload(setup_entry.entry_id)
    await hass.async_block_till_done()
    registry = dr.async_get(hass)
    assert registry.async_get_device_by_identifier(
        (DOMAIN, "cute0001"), setup_entry.entry_id
    )
    assert er.async_get(hass).async_get("sensor.ute_speed")


async def test_delete_device(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    mock_api: Callable[..., None],
    assets: list[dict[str, Any]],
    poll: Poll,
) -> None:
    """A device can be deleted once its asset is gone, and can come back."""
    registry = dr.async_get(hass)
    device = registry.async_get_device_by_identifier(
        (DOMAIN, "cute0001"), setup_entry.entry_id
    )
    assert device is not None
    assert not await async_remove_config_entry_device(hass, setup_entry, device)

    mock_api(assets[1:])
    await poll()
    assert await async_remove_config_entry_device(hass, setup_entry, device)
    registry.async_remove_device(device.id)
    await hass.async_block_till_done()
    assert hass.states.get("device_tracker.ute") is None

    mock_api(assets)
    await poll()
    assert state(hass, "device_tracker.ute") == "not_home"
    assert state(hass, "sensor.ute_speed") == "42"


async def test_rename(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    mock_api: Callable[..., None],
    assets: list[dict[str, Any]],
    poll: Poll,
) -> None:
    """A new name reaches the device, and the entity ids stay."""
    assets[0]["name"] = "Work ute"
    mock_api(assets)
    await poll()
    device = dr.async_get(hass).async_get_device_by_identifier(
        (DOMAIN, "cute0001"), setup_entry.entry_id
    )
    assert device is not None
    assert device.name == "Work ute"
    assert state(hass, "device_tracker.ute") == "not_home"


async def test_stale_speed_is_unknown(
    hass: HomeAssistant, setup_entry: MockConfigEntry, poll: Poll
) -> None:
    """A tracker that went quiet at 42 km/h is not still doing 42 km/h."""
    await poll(11 * 60)
    assert state(hass, "sensor.ute_speed") == STATE_UNKNOWN
    assert state(hass, "device_tracker.ute") == "not_home"


async def test_idle_phone_is_not_imported(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    mock_api: Callable[..., None],
    assets: list[dict[str, Any]],
) -> None:
    """Where a driver's phone was last seen is nobody's business here."""
    assets[0]["category"] = "person"
    mock_api(assets)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    devices = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    assert [device.name for device in devices] == ["Trailer"]


async def test_readings_that_start_disabled(
    hass: HomeAssistant, setup_entry: MockConfigEntry
) -> None:
    """Once enabled, each shows its own value."""
    registry = er.async_get(hass)
    for item in er.async_entries_for_config_entry(registry, setup_entry.entry_id):
        registry.async_update_entity(item.entity_id, disabled_by=None)
    await hass.config_entries.async_reload(setup_entry.entry_id)
    await hass.async_block_till_done()
    assert state(hass, "binary_sensor.ute_tracker_connection") == "on"
    assert state(hass, "sensor.ute_heading") == "270"
    assert state(hass, "sensor.ute_ruc_licence_end") == "115000"
    assert state(hass, "sensor.ute_ruc_meter") == "110400"
    assert state(hass, "sensor.ute_speed_limit") == "80"
    assert state(hass, "sensor.ute_tracker_battery_voltage") == "4.1"


@pytest.mark.parametrize(
    ("reading", "unit", "device_class", "state_class"),
    [
        ("speed", "km/h", "speed", "measurement"),
        ("odometer", "km", "distance", "total"),
        ("fuel_level", "%", None, "measurement"),
        ("supply_voltage", "V", "voltage", "measurement"),
        ("ruc_remaining", "km", "distance", "measurement"),
        ("next_service_odometer", "km", "distance", None),
        ("wof_expiry", None, "date", None),
        ("last_gps_fix", None, "timestamp", None),
    ],
)
async def test_units(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    reading: str,
    unit: str | None,
    device_class: str | None,
    state_class: str | None,
) -> None:
    """Statistics depend on these, and a later change would break them."""
    found = hass.states.get(f"sensor.ute_{reading}")
    assert found is not None
    assert found.attributes.get("unit_of_measurement") == unit
    assert found.attributes.get("device_class") == device_class
    assert found.attributes.get("state_class") == state_class


async def test_renamed_while_gone(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    mock_api: Callable[..., None],
    assets: list[dict[str, Any]],
    poll: Poll,
) -> None:
    """A name changed while the vehicle had no tracker is still picked up."""
    mock_api(assets[1:])
    await poll()
    assets[0]["name"] = "Work ute"
    mock_api(assets)
    await poll()
    tracker = hass.states.get("device_tracker.ute")
    assert tracker is not None
    assert tracker.attributes["friendly_name"] == "Work ute"


async def test_long_interval_rides_out_one_failure(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    mock_api: Callable[..., None],
    poll: Poll,
) -> None:
    """One missed poll is forgiven at any interval, two in a row are not."""
    hass.config_entries.async_update_entry(
        setup_entry, options={CONF_SCAN_INTERVAL_SECONDS: 600}
    )
    await hass.config_entries.async_reload(setup_entry.entry_id)
    await hass.async_block_till_done()
    mock_api(status=502, text="bad gateway")
    await poll(601)
    assert state(hass, "device_tracker.ute") == "not_home"
    await poll(601)
    assert state(hass, "device_tracker.ute") == STATE_UNAVAILABLE


async def test_short_outage_changes_nothing(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    mock_api: Callable[..., None],
    assets: list[dict[str, Any]],
    poll: Poll,
) -> None:
    """Entities ride out a short outage, then admit to a long one."""
    mock_api(status=500, json=api_error("internal"))
    await poll()
    assert state(hass, "device_tracker.ute") == "not_home"
    mock_api(status=429, json=api_error("rate_limited"))
    await poll()
    assert state(hass, "device_tracker.ute") == "not_home"

    await poll(5 * 60)
    assert state(hass, "device_tracker.ute") == STATE_UNAVAILABLE
    await poll()
    assert state(hass, "device_tracker.ute") == STATE_UNAVAILABLE

    mock_api(assets)
    await poll()
    assert state(hass, "device_tracker.ute") == "not_home"


@pytest.mark.parametrize("code", ["unauthorized", "forbidden"])
async def test_refused_key_asks_for_a_new_one(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    mock_api: Callable[..., None],
    poll: Poll,
    code: str,
) -> None:
    """A revoked key starts the flow for a new one, with no grace period."""
    mock_api(status=401, json=api_error(code))
    await poll()
    flows = hass.config_entries.flow.async_progress()
    assert [f["context"]["source"] for f in flows] == [SOURCE_REAUTH]
    assert state(hass, "device_tracker.ute") == STATE_UNAVAILABLE


@pytest.mark.parametrize("code", ["not_entitled", "internal", "rate_limited"])
async def test_setup_retries(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    mock_api: Callable[..., None],
    code: str,
) -> None:
    """Setup is tried again later when the key is not at fault."""
    status = {"not_entitled": 403, "internal": 500, "rate_limited": 429}[code]
    mock_api(status=status, json=api_error(code))
    await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert not hass.config_entries.flow.async_progress()


async def test_unload(hass: HomeAssistant, setup_entry: MockConfigEntry) -> None:
    """The entry unloads cleanly."""
    assert await hass.config_entries.async_unload(setup_entry.entry_id)
    assert setup_entry.state is ConfigEntryState.NOT_LOADED


async def test_diagnostics_give_nothing_away(
    hass: HomeAssistant, setup_entry: MockConfigEntry
) -> None:
    """No key, place, person or vehicle can be read from diagnostics."""
    hass.config_entries.async_update_entry(
        setup_entry,
        options={CONF_INCLUDED: ["cute0001"], CONF_EXCLUDED: ["ctrailer1"]},
    )
    result = await async_get_config_entry_diagnostics(hass, setup_entry)
    assert len(result["assets"]) == 2
    assert result["assets"][0]["category"] == "truck"
    text = str(result)
    for secret in (
        API_KEY,
        "cute0001",
        "ctrailer1",
        "Ute",
        "Ford",
        "ABC123",
        "VIN-SECRET-1",
        "350000000000001",
        "Sam Driver",
        "36.8485",
        "174.7633",
        "110500",
    ):
        assert secret not in text
