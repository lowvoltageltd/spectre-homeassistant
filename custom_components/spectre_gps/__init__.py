"""Spectre GPS: vehicle locations and readings from the Spectre customer API."""

from __future__ import annotations

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntry

from .const import DOMAIN
from .coordinator import SpectreConfigEntry, SpectreCoordinator

PLATFORMS = [Platform.BINARY_SENSOR, Platform.DEVICE_TRACKER, Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: SpectreConfigEntry) -> bool:
    """Set up Spectre GPS from a config entry."""
    coordinator = SpectreCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: SpectreConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_config_entry_device(
    hass: HomeAssistant, entry: SpectreConfigEntry, device: DeviceEntry
) -> bool:
    """Let a device be deleted once Spectre no longer lists it.

    Never done automatically: an asset drops out of the API while it has no
    tracker, and its history and automations should survive that.
    """
    return not any(
        domain == DOMAIN and asset_id in entry.runtime_data.data
        for domain, asset_id in device.identifiers
    )
