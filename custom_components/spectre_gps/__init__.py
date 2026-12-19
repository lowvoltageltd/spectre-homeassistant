"""Spectre GPS: vehicle locations and readings from the Spectre customer API."""

from __future__ import annotations

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr

from .const import DOMAIN
from .coordinator import SpectreConfigEntry, SpectreCoordinator
from .selection import is_imported

PLATFORMS = [Platform.BINARY_SENSOR, Platform.DEVICE_TRACKER, Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: SpectreConfigEntry) -> bool:
    """Set up Spectre GPS from a config entry."""
    coordinator = SpectreCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    _remove_unwanted_devices(hass, entry)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


@callback
def _remove_unwanted_devices(hass: HomeAssistant, entry: SpectreConfigEntry) -> None:
    """Remove the devices of vehicles that were unticked in the options."""
    registry = dr.async_get(hass)
    for device in dr.async_entries_for_config_entry(registry, entry.entry_id):
        if any(
            domain == DOMAIN and not is_imported(entry.options, asset_id)
            for domain, asset_id in device.identifiers
        ):
            registry.async_remove_device(device.id)


async def async_unload_entry(hass: HomeAssistant, entry: SpectreConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_config_entry_device(
    hass: HomeAssistant, entry: SpectreConfigEntry, device: dr.DeviceEntry
) -> bool:
    """Let a device be deleted once Spectre no longer lists it.

    Never done automatically: an asset drops out of the API while it has no
    tracker, and its history and automations should survive that.
    """
    return not any(
        domain == DOMAIN and asset_id in entry.runtime_data.data
        for domain, asset_id in device.identifiers
    )
