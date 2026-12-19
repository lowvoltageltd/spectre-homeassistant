"""Which of the vehicles the API lists are brought into Home Assistant."""

from __future__ import annotations

from collections.abc import Mapping, Set as AbstractSet
import re
from typing import Any

from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)

from .const import CONF_EXCLUDED, CONF_INCLUDED


def is_imported(options: Mapping[str, Any], asset_id: str) -> bool:
    """Return True if the asset is wanted.

    If the options name the assets to bring in, only those are. Otherwise every
    asset is, new ones too, apart from the ones that were turned down.
    """
    if (included := options.get(CONF_INCLUDED)) is not None:
        return asset_id in included
    return asset_id not in options.get(CONF_EXCLUDED, ())


def adds_new(options: Mapping[str, Any]) -> bool:
    """Return True if a vehicle that appears later is brought in."""
    return options.get(CONF_INCLUDED) is None


def selection_options(
    options: Mapping[str, Any],
    listed: AbstractSet[str],
    selected: AbstractSet[str],
    add_new: bool,
) -> dict[str, list[str]]:
    """Return the options for a choice made from the listed assets.

    A choice made earlier about an asset that is not listed now, such as one
    without a tracker, is kept. So the ones turned down are always stored, even
    while only the named ones are brought in.
    """
    turned_down = set(options.get(CONF_EXCLUDED, ())) - listed
    result = {CONF_EXCLUDED: sorted(turned_down | (listed - selected))}
    if not add_new:
        unlisted = set(options.get(CONF_INCLUDED) or ()) - listed
        result[CONF_INCLUDED] = sorted(unlisted | (listed & selected))
    return result


def chosen_assets(options: Mapping[str, Any]) -> set[str]:
    """Return every asset the options say something about."""
    return {*(options.get(CONF_INCLUDED) or ()), *options.get(CONF_EXCLUDED, ())}


def _sort_key(item: tuple[str, str]) -> tuple[list[tuple[bool, int, str]], str]:
    """Sort by name, with Truck 2 before Truck 10."""
    asset_id, name = item
    parts = re.findall(r"[0-9]+|[^0-9]+", name.casefold())
    return [
        (False, int(part), "") if part.isdecimal() else (True, 0, part)
        for part in parts
    ], asset_id


def vehicle_selector(names: Mapping[str, str]) -> SelectSelector:
    """Return a list of tick boxes, one for each vehicle."""
    return SelectSelector(
        SelectSelectorConfig(
            options=[
                SelectOptionDict(value=asset_id, label=name)
                for asset_id, name in sorted(names.items(), key=_sort_key)
            ],
            multiple=True,
            mode=SelectSelectorMode.LIST,
        )
    )
