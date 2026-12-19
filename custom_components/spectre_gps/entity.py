"""Shared parts of the Spectre GPS entities."""

from __future__ import annotations

from collections.abc import Callable, Iterable

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity, EntityDescription
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import Asset
from .const import DOMAIN, PORTAL_URL
from .coordinator import SpectreConfigEntry, SpectreCoordinator


class SpectreEntity(CoordinatorEntity[SpectreCoordinator]):
    """One reading of one asset."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: SpectreCoordinator,
        asset: Asset,
        description: EntityDescription,
    ) -> None:
        """Initialise the entity."""
        super().__init__(coordinator)
        self.entity_description = description
        # Kept while the asset is missing from the API: Home Assistant reads a
        # tracker's position even when it is unavailable.
        self.asset = asset
        self._attr_unique_id = unique_id(asset, description)
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, asset.id)},
            name=asset.name,
            manufacturer=asset.make,
            model=asset.model,
            configuration_url=f"{PORTAL_URL}/devices?asset={asset.id}",
        )

    @property
    def available(self) -> bool:
        """Return False once the API no longer lists the asset."""
        return super().available and self.asset.id in self.coordinator.data

    @callback
    def _handle_coordinator_update(self) -> None:
        """Take the asset's latest data."""
        self.asset = self.coordinator.data.get(self.asset.id, self.asset)
        super()._handle_coordinator_update()


def unique_id(asset: Asset, description: EntityDescription) -> str:
    """Return the unique id of one reading of one asset."""
    return f"{asset.id}_{description.key}"


@callback
def async_add_asset_entities[DescriptionT: EntityDescription](
    hass: HomeAssistant,
    entry: SpectreConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
    platform: str,
    descriptions: Iterable[DescriptionT],
    has_value: Callable[[DescriptionT, Asset], bool],
    entity_class: Callable[[SpectreCoordinator, Asset, DescriptionT], Entity],
) -> None:
    """Add entities now, and later for new assets and new readings.

    A reading gets an entity once the asset has sent it, so a trailer is not
    given a fuel gauge. An entity that already exists is always restored, even
    if its reading is missing at that moment.
    """
    coordinator = entry.runtime_data
    registry = er.async_get(hass)
    added: set[str] = set()

    @callback
    def add_new() -> None:
        new: list[Entity] = []
        present: set[str] = set()
        for asset in coordinator.data.values():
            for description in descriptions:
                uid = unique_id(asset, description)
                present.add(uid)
                registered = registry.async_get_entity_id(platform, DOMAIN, uid)
                # Not registered any more: its device was deleted while the
                # asset was gone, so it needs a new entity.
                if uid in added and registered:
                    continue
                if registered or has_value(description, asset):
                    added.add(uid)
                    new.append(entity_class(coordinator, asset, description))
        if new:
            async_add_entities(new)

    add_new()
    entry.async_on_unload(coordinator.async_add_listener(add_new))
