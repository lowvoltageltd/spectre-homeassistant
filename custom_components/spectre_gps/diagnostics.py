"""Diagnostics, safe to attach to a public issue."""

from __future__ import annotations

from dataclasses import fields
from typing import Any

from homeassistant.core import HomeAssistant

from .api import Asset
from .coordinator import SpectreConfigEntry
from .selection import adds_new

# An allowlist: these values say nothing about who, which vehicle or where.
# Every other field is only reported as present, so a new one cannot leak.
SAFE_FIELDS = frozenset({"category", "status", "ignition", "fix_time"})


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: SpectreConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    coordinator = entry.runtime_data
    return {
        # Counts only: the ids belong to somebody's vehicles.
        "assets_listed": len(coordinator.all_assets),
        "adds_new_vehicles": adds_new(entry.options),
        "update_interval": str(coordinator.update_interval),
        "last_update_success": coordinator.last_update_success,
        "assets": [_describe(asset) for asset in (coordinator.data or {}).values()],
    }


def _describe(asset: Asset) -> dict[str, Any]:
    """Return the safe values of an asset, and which others it has."""
    described: dict[str, Any] = {}
    for field in fields(asset):
        value = getattr(asset, field.name)
        if field.name in SAFE_FIELDS:
            described[field.name] = value
        else:
            described[field.name] = "present" if value is not None else None
    return described
