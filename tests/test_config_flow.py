"""Tests for the setup, re-authentication and options flows."""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
from typing import Any

from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import CONF_API_KEY
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType, InvalidData
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.spectre_gps.const import CONF_SCAN_INTERVAL_SECONDS, DOMAIN

from .conftest import API_KEY, OTHER_KEY, TRAILER, UTE, api_error


async def submit(
    hass: HomeAssistant, flow: dict[str, Any], api_key: str
) -> dict[str, Any]:
    """Fill in the key and press submit."""
    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {CONF_API_KEY: api_key}
    )
    await hass.async_block_till_done()
    return result


async def start(hass: HomeAssistant) -> dict[str, Any]:
    """Open the setup form."""
    flow = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert flow["type"] is FlowResultType.FORM
    assert flow["errors"] == {}
    return flow


async def test_setup(hass: HomeAssistant, mock_api: Callable[..., None]) -> None:
    """A good key sets the integration up, stray spaces and all."""
    mock_api([UTE])
    result = await submit(hass, await start(hass), f" {API_KEY}\n")
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Spectre GPS"
    assert result["data"] == {CONF_API_KEY: API_KEY}
    assert hass.states.get("device_tracker.ute") is not None


@pytest.mark.parametrize(
    ("answer", "error"),
    [
        ({"status": 401, "json": api_error("unauthorized")}, "invalid_auth"),
        ({"status": 403, "json": api_error("forbidden")}, "missing_scope"),
        ({"status": 403, "json": api_error("not_entitled")}, "not_entitled"),
        ({"status": 429, "json": api_error("rate_limited")}, "cannot_connect"),
        ({"status": 502, "text": "bad gateway"}, "cannot_connect"),
        ({"exc": RuntimeError("boom")}, "unknown"),
    ],
)
async def test_setup_error_then_success(
    hass: HomeAssistant,
    mock_api: Callable[..., None],
    answer: dict[str, Any],
    error: str,
) -> None:
    """Each failure is named, and the form can be sent again."""
    mock_api(**answer)
    result = await submit(hass, await start(hass), API_KEY)
    assert result["errors"] == {"base": error}
    mock_api([UTE])
    result = await submit(hass, result, API_KEY)
    assert result["type"] is FlowResultType.CREATE_ENTRY


@pytest.mark.parametrize("key", [API_KEY, OTHER_KEY])
async def test_same_vehicles_twice(
    hass: HomeAssistant, setup_entry: MockConfigEntry, key: str
) -> None:
    """Neither the same key nor another one for the same vehicles is added."""
    result = await submit(hass, await start(hass), key)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_second_organisation(
    hass: HomeAssistant, setup_entry: MockConfigEntry, mock_api: Callable[..., None]
) -> None:
    """A key for other vehicles can be added alongside."""
    mock_api([TRAILER | {"id": "cother"}])
    result = await submit(hass, await start(hass), OTHER_KEY)
    assert result["type"] is FlowResultType.CREATE_ENTRY


@pytest.mark.parametrize("kind", ["reauth", "reconfigure"])
async def test_replace_key(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    mock_api: Callable[..., None],
    assets: list[dict[str, Any]],
    kind: str,
) -> None:
    """The key can be replaced, but not with another organisation's."""
    flow = await getattr(setup_entry, f"start_{kind}_flow")(hass)
    assert flow["type"] is FlowResultType.FORM

    mock_api([TRAILER | {"id": "cother"}])
    result = await submit(hass, flow, OTHER_KEY)
    assert result["errors"] == {"base": "wrong_account"}
    assert setup_entry.data[CONF_API_KEY] == API_KEY

    mock_api(assets)
    result = await submit(hass, result, OTHER_KEY)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == f"{kind}_successful"
    assert setup_entry.data[CONF_API_KEY] == OTHER_KEY


async def test_options(hass: HomeAssistant, setup_entry: MockConfigEntry) -> None:
    """The poll interval can be changed, within limits, and applies at once."""
    assert setup_entry.runtime_data.update_interval == timedelta(seconds=60)
    flow = await hass.config_entries.options.async_init(setup_entry.entry_id)
    with pytest.raises(InvalidData):
        await hass.config_entries.options.async_configure(
            flow["flow_id"], {CONF_SCAN_INTERVAL_SECONDS: 5}
        )
    result = await hass.config_entries.options.async_configure(
        flow["flow_id"], {CONF_SCAN_INTERVAL_SECONDS: 15.0}
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert setup_entry.options == {CONF_SCAN_INTERVAL_SECONDS: 15}
    assert setup_entry.runtime_data.update_interval == timedelta(seconds=15)


@pytest.mark.parametrize("kind", ["reauth", "reconfigure"])
async def test_replace_key_cannot_take_another_entrys_vehicles(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    mock_api: Callable[..., None],
    assets: list[dict[str, Any]],
    kind: str,
) -> None:
    """Two entries never share a vehicle."""
    boat = TRAILER | {"id": "cboat"}
    mock_api([boat])
    await submit(hass, await start(hass), OTHER_KEY)
    flow = await getattr(setup_entry, f"start_{kind}_flow")(hass)
    mock_api([*assets, boat])
    result = await submit(hass, flow, "spk_live_" + "c" * 32)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert setup_entry.data[CONF_API_KEY] == API_KEY
