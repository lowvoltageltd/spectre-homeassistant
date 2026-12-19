"""Shared fixtures."""

from __future__ import annotations

from collections.abc import Callable
from copy import deepcopy
from typing import Any

from homeassistant.const import CONF_API_KEY
from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.spectre_gps.const import DOMAIN

# Spelled out, so a change of host does not go unnoticed.
ASSETS_URL = "https://app.spectre-gps.co.nz/api/public/v1/assets"
API_KEY = "spk_live_" + "a" * 32
OTHER_KEY = "spk_live_" + "b" * 32

UTE: dict[str, Any] = {
    "object": "asset",
    "id": "cute0001",
    "name": "Ute",
    "category": "truck",
    "make": "Ford",
    "model": "Ranger",
    "year_of_manufacture": 2021,
    "registration_number": "ABC123",
    "vin": "VIN-SECRET-1",
    "speed_limit_kmh": 80,
    "compliance": {
        "wof_expiry_date": "2027-03-01",
        "rego_expiry_date": "2027-04-02",
        "next_service_date": "2027-05-03",
        "next_service_odometer_km": 120000,
    },
    "ruc": {
        "meter": "odometer",
        "meter_km": 110400,
        "licence_end_km": 115000,
        "remaining_km": 4600,
        "expired": False,
    },
    "default_driver": {"id": "cdriver", "name": "Sam Driver"},
    "device": {
        "id": "dev_1",
        "imei": "350000000000001",
        "model": "MODEL-X",
        "status": "online",
    },
    "latest_position": {
        "fix_time": "2026-12-19T00:00:00.000Z",
        "latitude": -36.8485,
        "longitude": 174.7633,
        "speed_kmh": 42,
        "course": 270,
        "odometer_km": 110500,
        "ignition": True,
        "battery_v": 4.1,
        "power_v": 13.9,
        "fuel_level_pct": 60,
    },
}

# A trailer that has not reported yet: only the fields the API always sends.
TRAILER: dict[str, Any] = {"object": "asset", "id": "ctrailer1", "name": "Trailer"}


@pytest.fixture(autouse=True)
def _custom_integrations(enable_custom_integrations: None) -> None:
    """Let Home Assistant load the integration from this repository."""


@pytest.fixture
def assets() -> list[dict[str, Any]]:
    """Return the assets the mocked API lists. Tests may change them."""
    return [deepcopy(UTE), deepcopy(TRAILER)]


@pytest.fixture
def mock_api(aioclient_mock: AiohttpClientMocker) -> Callable[..., None]:
    """Return a function that sets what the API answers from now on."""

    def set_answer(assets: list[Any] | None = None, **kwargs: Any) -> None:
        aioclient_mock.clear_requests()
        if assets is not None:
            kwargs["json"] = {"data": assets}
        aioclient_mock.get(ASSETS_URL, **kwargs)

    return set_answer


def api_error(code: str) -> dict[str, Any]:
    """Return the API's error body."""
    return {"error": {"code": code, "message": "x", "request_id": "r"}}


@pytest.fixture
def entry(hass: HomeAssistant) -> MockConfigEntry:
    """Return a config entry that is not set up yet."""
    entry = MockConfigEntry(
        domain=DOMAIN, title="Spectre GPS", data={CONF_API_KEY: API_KEY}
    )
    entry.add_to_hass(hass)
    return entry


@pytest.fixture
async def setup_entry(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    mock_api: Callable[..., None],
    assets: list[dict[str, Any]],
    freezer: Any,
) -> MockConfigEntry:
    """Set the integration up shortly after the ute's last fix."""
    freezer.move_to("2026-12-19T00:00:30Z")
    mock_api(assets)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry
