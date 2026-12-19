"""Where each asset is."""

from __future__ import annotations

from typing import Any

from homeassistant.components.device_tracker import (
    SourceType,
    TrackerEntity,
    TrackerEntityDescription,
)
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import SpectreConfigEntry
from .entity import SpectreEntity, async_add_asset_entities

PARALLEL_UPDATES = 0

# name=None: the tracker is the asset's main entity and takes its name.
DESCRIPTION = TrackerEntityDescription(key="location", name=None)

ICONS = {
    "boat": "mdi:ferry",
    "bus": "mdi:bus",
    "car": "mdi:car",
    "excavator": "mdi:excavator",
    "machinery": "mdi:bulldozer",
    "motorcycle": "mdi:motorbike",
    "tractor": "mdi:tractor",
    "truck": "mdi:truck",
    "van": "mdi:van-utility",
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SpectreConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add a tracker for every asset."""
    async_add_asset_entities(
        hass,
        entry,
        async_add_entities,
        Platform.DEVICE_TRACKER,
        (DESCRIPTION,),
        lambda _description, _asset: True,
        SpectreTracker,
    )


class SpectreTracker(SpectreEntity, TrackerEntity):
    """The asset's last known position."""

    _attr_source_type = SourceType.GPS

    @property
    def force_update(self) -> bool:
        """Only record a position when something changed.

        The base class records every poll, which for a parked vehicle is 1,440
        identical rows a day.
        """
        return False

    @property
    def latitude(self) -> float | None:
        """Return the latitude."""
        return self.asset.latitude

    @property
    def longitude(self) -> float | None:
        """Return the longitude."""
        return self.asset.longitude

    @property
    def icon(self) -> str:
        """Return an icon for the kind of asset."""
        return ICONS.get(self.asset.category or "", "mdi:map-marker")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the category and registration plate, if known."""
        attributes = {
            "category": self.asset.category,
            "registration": self.asset.registration,
        }
        return {key: value for key, value in attributes.items() if value is not None}
