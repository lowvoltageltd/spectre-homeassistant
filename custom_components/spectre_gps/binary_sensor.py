"""On/off readings of each asset."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import Asset
from .coordinator import SpectreConfigEntry
from .entity import SpectreEntity, async_add_asset_entities

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class SpectreBinarySensorDescription(BinarySensorEntityDescription):
    """Describes an on/off reading."""

    value_fn: Callable[[Asset], bool | None]


BINARY_SENSORS = (
    SpectreBinarySensorDescription(
        key="ignition",
        translation_key="ignition",
        value_fn=lambda asset: asset.ignition,
    ),
    SpectreBinarySensorDescription(
        key="connection",
        translation_key="connection",
        device_class=BinarySensorDeviceClass.CONNECTIVITY,
        entity_category=EntityCategory.DIAGNOSTIC,
        # Off is normal for a parked vehicle: trackers close the connection
        # between check-ins.
        entity_registry_enabled_default=False,
        value_fn=lambda asset: asset.status == "online" if asset.status else None,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SpectreConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the on/off readings each asset has."""
    async_add_asset_entities(
        hass,
        entry,
        async_add_entities,
        Platform.BINARY_SENSOR,
        BINARY_SENSORS,
        lambda description, asset: description.value_fn(asset) is not None,
        SpectreBinarySensor,
    )


class SpectreBinarySensor(SpectreEntity, BinarySensorEntity):
    """An on/off reading."""

    entity_description: SpectreBinarySensorDescription

    @property
    def is_on(self) -> bool | None:
        """Return the reading."""
        return self.entity_description.value_fn(self.asset)
