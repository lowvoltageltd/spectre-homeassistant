"""Tests for the API client."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Any
from unittest.mock import patch

from aiohttp import ClientConnectionError
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
import pytest
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.spectre_gps.api import (
    Asset,
    SpectreAuthError,
    SpectreClient,
    SpectreConnectionError,
    SpectreError,
    SpectreNotEntitledError,
    SpectreRateLimitError,
    SpectreScopeError,
)

from .conftest import API_KEY, UTE, api_error


async def test_parses_every_field() -> None:
    """Every documented field lands where it should."""
    assert Asset.from_api(UTE) == Asset(
        id="cute0001",
        name="Ute",
        category="truck",
        make="Ford",
        model="Ranger",
        registration="ABC123",
        status="online",
        driver="Sam Driver",
        fix_time=datetime(2026, 12, 19, tzinfo=UTC),
        latitude=-36.8485,
        longitude=174.7633,
        speed=42,
        speed_limit=80,
        heading=270,
        odometer=110500,
        ignition=True,
        supply_voltage=13.9,
        battery_voltage=4.1,
        fuel_level=60,
        wof_expiry=date(2027, 3, 1),
        registration_expiry=date(2027, 4, 2),
        next_service_date=date(2027, 5, 3),
        next_service_odometer=120000,
        ruc_meter=110400,
        ruc_licence_end=115000,
        ruc_remaining=4600,
    )


def test_odometer_zero_means_no_reading() -> None:
    """The API documents 0 as no reading."""
    asset = Asset.from_api({"id": "a", "latest_position": {"odometer_km": 0}})
    assert asset is not None
    assert asset.odometer is None


def test_ruc_remaining_zero_and_below_are_readings() -> None:
    """A licence that has run out must not look like a missing one."""
    for km in (0, -250):
        asset = Asset.from_api({"id": "a", "ruc": {"remaining_km": km}})
        assert asset is not None
        assert asset.ruc_remaining == km


@pytest.mark.parametrize(
    "bad",
    [
        {"latitude": "x", "longitude": 1},
        {"latitude": 1},
        {"latitude": 91, "longitude": 1},
        {"latitude": 1, "longitude": float("nan")},
        {"latitude": True, "longitude": True},
        None,
        "nonsense",
    ],
)
def test_bad_position_is_no_position(bad: Any) -> None:
    """A position is used whole or not at all."""
    asset = Asset.from_api({"id": "a", "latest_position": bad})
    assert asset is not None
    assert (asset.latitude, asset.longitude) == (None, None)


def test_bad_dates_are_ignored() -> None:
    """A date that cannot be read is left out."""
    asset = Asset.from_api(
        {
            "id": "a",
            "compliance": {"wof_expiry_date": "soon", "rego_expiry_date": 5},
            "latest_position": {"fix_time": "yesterday"},
        }
    )
    assert asset is not None
    assert asset.wof_expiry is None
    assert asset.registration_expiry is None
    assert asset.fix_time is None


@pytest.mark.parametrize("model", ["iPhone", "Android"])
def test_phone_standing_in_for_a_tracker(model: str) -> None:
    """A phone's ignition and connection say nothing about the vehicle."""
    asset = Asset.from_api(UTE | {"device": {"model": model, "status": "online"}})
    assert asset is not None
    assert asset.ignition is None
    assert asset.status is None
    assert asset.speed == 42


async def test_redirects_are_not_followed(
    hass: HomeAssistant, mock_api: Callable[..., None]
) -> None:
    """The key only ever goes to Spectre."""
    mock_api([])
    session = async_get_clientsession(hass)
    with patch.object(session, "get", wraps=session.get) as get:
        await SpectreClient(session, API_KEY).async_get_assets()
    assert get.call_args.kwargs["allow_redirects"] is False


async def test_request(
    hass: HomeAssistant,
    mock_api: Callable[..., None],
    aioclient_mock: AiohttpClientMocker,
) -> None:
    """The key goes in the header, and unusable rows are skipped."""
    mock_api([UTE, {"name": "no id"}, "junk"])
    client = SpectreClient(async_get_clientsession(hass), API_KEY)
    assert list(await client.async_get_assets()) == ["cute0001"]
    _method, url, _data, headers = aioclient_mock.mock_calls[0]
    assert headers["Authorization"] == f"Bearer {API_KEY}"
    assert API_KEY not in str(url)


@pytest.mark.parametrize("reverse", [False, True])
async def test_listed_twice_keeps_the_newer_fix(
    hass: HomeAssistant, mock_api: Callable[..., None], reverse: bool
) -> None:
    """A vehicle listed twice is where its newer fix says."""
    rows = [
        {"id": "a", "latest_position": {"fix_time": "2026-12-19T01:00:00Z"}},
        {"id": "a", "latest_position": {"fix_time": "2026-12-19T02:00:00Z"}},
        {"id": "a"},
    ]
    mock_api(rows[::-1] if reverse else rows)
    client = SpectreClient(async_get_clientsession(hass), API_KEY)
    assets = await client.async_get_assets()
    assert assets["a"].fix_time == datetime(2026, 12, 19, 2, tzinfo=UTC)


@pytest.mark.parametrize(
    ("answer", "error"),
    [
        ({"status": 401, "json": api_error("unauthorized")}, SpectreAuthError),
        ({"status": 403, "json": api_error("forbidden")}, SpectreScopeError),
        ({"status": 403, "json": api_error("not_entitled")}, SpectreNotEntitledError),
        ({"status": 429, "json": api_error("rate_limited")}, SpectreRateLimitError),
        ({"status": 500, "json": api_error("internal")}, SpectreConnectionError),
        # From something in between: says nothing about the key.
        ({"status": 403, "text": "<html>blocked</html>"}, SpectreConnectionError),
        ({"status": 401, "text": ""}, SpectreConnectionError),
        ({"status": 302, "text": ""}, SpectreConnectionError),
        ({"status": 200, "text": "<html>maintenance</html>"}, SpectreConnectionError),
        ({"status": 200, "json": {"data": None}}, SpectreConnectionError),
        ({"status": 200, "json": []}, SpectreConnectionError),
        ({"exc": ClientConnectionError()}, SpectreConnectionError),
        ({"exc": TimeoutError()}, SpectreConnectionError),
    ],
)
async def test_errors(
    hass: HomeAssistant,
    mock_api: Callable[..., None],
    answer: dict[str, Any],
    error: type[SpectreError],
) -> None:
    """Each failure maps to the right error."""
    mock_api(**answer)
    client = SpectreClient(async_get_clientsession(hass), API_KEY)
    with pytest.raises(error) as caught:
        await client.async_get_assets()
    assert caught.type is error


@pytest.mark.parametrize(
    ("header", "seconds"), [("12", 12), ("junk", 60), ("0", 1), ("nan", 60)]
)
async def test_retry_after(
    hass: HomeAssistant, mock_api: Callable[..., None], header: str, seconds: float
) -> None:
    """The wait is read from the header, within reason."""
    mock_api(
        status=429, json=api_error("rate_limited"), headers={"Retry-After": header}
    )
    client = SpectreClient(async_get_clientsession(hass), API_KEY)
    with pytest.raises(SpectreRateLimitError) as caught:
        await client.async_get_assets()
    assert caught.value.retry_after == seconds


@pytest.mark.parametrize("key", ["", "hunter2", "spk_live_", "spk_live_abc\r\nX: y"])
async def test_not_a_key_is_never_sent(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, key: str
) -> None:
    """Something pasted by mistake stays on this machine."""
    client = SpectreClient(async_get_clientsession(hass), key)
    with pytest.raises(SpectreAuthError):
        await client.async_get_assets()
    assert aioclient_mock.call_count == 0
