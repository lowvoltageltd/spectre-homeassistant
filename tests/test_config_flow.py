"""Tests for the setup, re-authentication and options flows."""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
from typing import Any

from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import CONF_API_KEY
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType, InvalidData
from homeassistant.helpers import device_registry as dr
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.spectre_gps.const import (
    CONF_EXCLUDED,
    CONF_INCLUDED,
    CONF_SCAN_INTERVAL_SECONDS,
    DOMAIN,
)
from custom_components.spectre_gps.selection import vehicle_selector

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


async def pick(
    hass: HomeAssistant, result: dict[str, Any], step: str
) -> dict[str, Any]:
    """Answer the question about which vehicles to bring in."""
    assert result["type"] is FlowResultType.MENU
    assert result["step_id"] == "vehicles"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": step}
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
    # Everything else keeps its default.
    result = await hass.config_entries.options.async_configure(
        flow["flow_id"], {CONF_SCAN_INTERVAL_SECONDS: 15.0}
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert setup_entry.options == {CONF_SCAN_INTERVAL_SECONDS: 15, CONF_EXCLUDED: []}
    assert setup_entry.runtime_data.update_interval == timedelta(seconds=15)
    assert hass.states.get("device_tracker.trailer") is not None


@pytest.mark.parametrize(
    ("add_new", "options"),
    [
        (True, {CONF_EXCLUDED: ["ctrailer1"]}),
        (False, {CONF_INCLUDED: ["cute0001"], CONF_EXCLUDED: ["ctrailer1"]}),
    ],
)
async def test_choose_vehicles_at_setup(
    hass: HomeAssistant,
    mock_api: Callable[..., None],
    add_new: bool,
    options: dict[str, Any],
) -> None:
    """Only the ticked vehicles are brought in."""
    mock_api([UTE, TRAILER])
    result = await submit(hass, await start(hass), API_KEY)
    result = await pick(hass, result, "choose_vehicles")
    assert result["type"] is FlowResultType.FORM
    # Nothing is ticked, and new vehicles stay out, unless the user says so.
    assert result["data_schema"]({}) == {"vehicles": [], "add_new_vehicles": False}
    (selector, *_) = result["data_schema"].schema.values()
    assert selector.config["options"] == [
        {"value": "ctrailer1", "label": "Trailer"},
        {"value": "cute0001", "label": "Ute (ABC123)"},
    ]
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"vehicles": []}
    )
    assert result["errors"] == {"base": "no_vehicles"}
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"vehicles": ["cute0001"], "add_new_vehicles": add_new}
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["options"] == options
    assert hass.states.get("device_tracker.ute") is not None
    assert hass.states.get("device_tracker.trailer") is None


async def test_all_vehicles_at_setup(
    hass: HomeAssistant, mock_api: Callable[..., None]
) -> None:
    """Every vehicle comes in, and so will new ones."""
    mock_api([UTE, TRAILER])
    result = await submit(hass, await start(hass), API_KEY)
    result = await pick(hass, result, "all_vehicles")
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["options"] == {}
    assert hass.states.get("device_tracker.ute") is not None
    assert hass.states.get("device_tracker.trailer") is not None


def test_vehicles_are_sorted_as_people_would() -> None:
    """Truck 2 comes before Truck 10."""
    selector = vehicle_selector(
        {"a": "Truck 10", "b": "truck 2", "c": "Boat", "d": "4"}
    )
    assert [option["label"] for option in selector.config["options"]] == [
        "4",
        "Boat",
        "truck 2",
        "Truck 10",
    ]


async def choose(hass: HomeAssistant, entry: MockConfigEntry, **choice: Any) -> None:
    """Fill in the options form."""
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(flow["flow_id"], choice)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()


async def test_untick_and_tick_again(
    hass: HomeAssistant, setup_entry: MockConfigEntry
) -> None:
    """Unticking removes the device and its entities, ticking brings them back."""
    registry = dr.async_get(hass)
    await choose(hass, setup_entry, vehicles=["ctrailer1"])
    assert hass.states.get("device_tracker.ute") is None
    assert hass.states.get("sensor.ute_speed") is None
    assert [
        device.name
        for device in dr.async_entries_for_config_entry(registry, setup_entry.entry_id)
    ] == ["Trailer"]

    await choose(hass, setup_entry, vehicles=["ctrailer1", "cute0001"])
    assert hass.states.get("device_tracker.ute") is not None
    assert hass.states.get("sensor.ute_speed") is not None


@pytest.mark.parametrize("add_new", [True, False])
async def test_new_vehicle_follows_the_choice(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    mock_api: Callable[..., None],
    assets: list[dict[str, Any]],
    add_new: bool,
) -> None:
    """A vehicle added later comes in only if that was wanted."""
    await choose(hass, setup_entry, vehicles=["cute0001"], add_new_vehicles=add_new)
    mock_api([*assets, TRAILER | {"id": "cboat", "name": "Boat"}])
    await setup_entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert (hass.states.get("device_tracker.boat") is not None) is add_new
    assert hass.states.get("device_tracker.trailer") is None


async def test_choice_is_kept_while_a_vehicle_is_gone(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    mock_api: Callable[..., None],
    assets: list[dict[str, Any]],
) -> None:
    """Changing the options does not forget an unticked vehicle without a tracker."""
    await choose(hass, setup_entry, vehicles=["cute0001"])
    mock_api(assets[:1])
    await setup_entry.runtime_data.async_refresh()
    await choose(hass, setup_entry, scan_interval_seconds=30)
    assert setup_entry.options[CONF_EXCLUDED] == ["ctrailer1"]


async def test_options_while_spectre_is_down(
    hass: HomeAssistant, setup_entry: MockConfigEntry, mock_api: Callable[..., None]
) -> None:
    """The vehicles already set up can still be unticked."""
    mock_api(status=502, text="bad gateway")
    await hass.config_entries.async_reload(setup_entry.entry_id)
    await hass.async_block_till_done()
    await choose(hass, setup_entry, vehicles=["cute0001"])
    assert setup_entry.options[CONF_EXCLUDED] == ["ctrailer1"]


@pytest.mark.parametrize("down", [True, False])
async def test_unticked_vehicle_stays_out_when_not_shown(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    mock_api: Callable[..., None],
    assets: list[dict[str, Any]],
    down: bool,
) -> None:
    """Letting new vehicles in does not bring back one that was turned down."""
    await choose(hass, setup_entry, vehicles=["cute0001"], add_new_vehicles=False)
    if down:
        mock_api(status=502, text="bad gateway")
    else:
        mock_api(assets[:1])
    await hass.config_entries.async_reload(setup_entry.entry_id)
    await hass.async_block_till_done()
    await choose(hass, setup_entry, add_new_vehicles=True)
    mock_api(assets)
    await hass.config_entries.async_reload(setup_entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get("device_tracker.ute") is not None
    assert hass.states.get("device_tracker.trailer") is None


@pytest.mark.parametrize("add_new", [True, False])
@pytest.mark.parametrize("kind", ["reauth", "reconfigure"])
async def test_replace_key_while_ticked_vehicle_is_gone(
    hass: HomeAssistant,
    setup_entry: MockConfigEntry,
    mock_api: Callable[..., None],
    assets: list[dict[str, Any]],
    kind: str,
    add_new: bool,
) -> None:
    """An unticked vehicle is enough to recognise the organisation by."""
    await choose(hass, setup_entry, vehicles=["cute0001"], add_new_vehicles=add_new)
    flow = await getattr(setup_entry, f"start_{kind}_flow")(hass)
    mock_api([TRAILER | {"id": "cboat"}])
    result = await submit(hass, flow, OTHER_KEY)
    assert result["errors"] == {"base": "wrong_account"}
    mock_api(assets[1:])
    result = await submit(hass, flow, OTHER_KEY)
    assert result["type"] is FlowResultType.ABORT
    assert setup_entry.data[CONF_API_KEY] == OTHER_KEY


async def test_options_leave_out_another_entrys_vehicles(
    hass: HomeAssistant, setup_entry: MockConfigEntry, mock_api: Callable[..., None]
) -> None:
    """A vehicle that another entry has cannot be ticked, and stays turned down."""
    await choose(hass, setup_entry, vehicles=["cute0001"])
    mock_api([TRAILER])
    result = await submit(hass, await start(hass), OTHER_KEY)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    flow = await hass.config_entries.options.async_init(setup_entry.entry_id)
    (selector, *_) = flow["data_schema"].schema.values()
    assert [option["value"] for option in selector.config["options"]] == ["cute0001"]
    await choose(hass, setup_entry, scan_interval_seconds=30)
    assert setup_entry.options[CONF_EXCLUDED] == ["ctrailer1"]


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
