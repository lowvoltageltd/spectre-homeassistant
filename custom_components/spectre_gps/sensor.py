"""Measurements and dates of each asset."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    DEGREE,
    PERCENTAGE,
    EntityCategory,
    Platform,
    UnitOfElectricPotential,
    UnitOfLength,
    UnitOfSpeed,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .api import Asset
from .const import MOVING_FIX_MAX_AGE
from .coordinator import SpectreConfigEntry
from .entity import SpectreEntity, async_add_asset_entities

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class SpectreSensorDescription(SensorEntityDescription):
    """Describes a reading."""

    value_fn: Callable[[Asset], str | float | date | datetime | None]


def _current_speed(asset: Asset) -> float | None:
    """Return the speed, unless it is left over from a tracker gone quiet."""
    if (
        asset.speed
        and asset.fix_time
        and dt_util.utcnow() - asset.fix_time > MOVING_FIX_MAX_AGE
    ):
        return None
    return asset.speed


SENSORS = (
    SpectreSensorDescription(
        key="speed",
        device_class=SensorDeviceClass.SPEED,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfSpeed.KILOMETERS_PER_HOUR,
        suggested_display_precision=0,
        value_fn=_current_speed,
    ),
    SpectreSensorDescription(
        key="odometer",
        translation_key="odometer",
        device_class=SensorDeviceClass.DISTANCE,
        # Not TOTAL_INCREASING: an odometer can be corrected downwards, which
        # that would count as a reset and add the whole reading again.
        state_class=SensorStateClass.TOTAL,
        native_unit_of_measurement=UnitOfLength.KILOMETERS,
        suggested_display_precision=0,
        value_fn=lambda asset: asset.odometer,
    ),
    SpectreSensorDescription(
        key="fuel_level",
        translation_key="fuel_level",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        suggested_display_precision=0,
        value_fn=lambda asset: asset.fuel_level,
    ),
    SpectreSensorDescription(
        key="supply_voltage",
        translation_key="supply_voltage",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        suggested_display_precision=1,
        value_fn=lambda asset: asset.supply_voltage,
    ),
    SpectreSensorDescription(
        key="driver",
        translation_key="driver",
        value_fn=lambda asset: asset.driver[:255] if asset.driver else None,
    ),
    SpectreSensorDescription(
        key="wof_expiry",
        translation_key="wof_expiry",
        device_class=SensorDeviceClass.DATE,
        value_fn=lambda asset: asset.wof_expiry,
    ),
    SpectreSensorDescription(
        key="registration_expiry",
        translation_key="registration_expiry",
        device_class=SensorDeviceClass.DATE,
        value_fn=lambda asset: asset.registration_expiry,
    ),
    SpectreSensorDescription(
        key="next_service_date",
        translation_key="next_service_date",
        device_class=SensorDeviceClass.DATE,
        value_fn=lambda asset: asset.next_service_date,
    ),
    SpectreSensorDescription(
        key="next_service_odometer",
        translation_key="next_service_odometer",
        device_class=SensorDeviceClass.DISTANCE,
        native_unit_of_measurement=UnitOfLength.KILOMETERS,
        suggested_display_precision=0,
        value_fn=lambda asset: asset.next_service_odometer,
    ),
    SpectreSensorDescription(
        key="ruc_remaining",
        translation_key="ruc_remaining",
        device_class=SensorDeviceClass.DISTANCE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfLength.KILOMETERS,
        suggested_display_precision=0,
        value_fn=lambda asset: asset.ruc_remaining,
    ),
    SpectreSensorDescription(
        key="ruc_meter",
        translation_key="ruc_meter",
        device_class=SensorDeviceClass.DISTANCE,
        native_unit_of_measurement=UnitOfLength.KILOMETERS,
        suggested_display_precision=0,
        entity_registry_enabled_default=False,
        value_fn=lambda asset: asset.ruc_meter,
    ),
    SpectreSensorDescription(
        key="ruc_licence_end",
        translation_key="ruc_licence_end",
        device_class=SensorDeviceClass.DISTANCE,
        native_unit_of_measurement=UnitOfLength.KILOMETERS,
        suggested_display_precision=0,
        entity_registry_enabled_default=False,
        value_fn=lambda asset: asset.ruc_licence_end,
    ),
    SpectreSensorDescription(
        key="speed_limit",
        translation_key="speed_limit",
        device_class=SensorDeviceClass.SPEED,
        native_unit_of_measurement=UnitOfSpeed.KILOMETERS_PER_HOUR,
        suggested_display_precision=0,
        entity_registry_enabled_default=False,
        value_fn=lambda asset: asset.speed_limit,
    ),
    SpectreSensorDescription(
        key="heading",
        translation_key="heading",
        state_class=SensorStateClass.MEASUREMENT_ANGLE,
        native_unit_of_measurement=DEGREE,
        suggested_display_precision=0,
        entity_registry_enabled_default=False,
        value_fn=lambda asset: asset.heading,
    ),
    SpectreSensorDescription(
        key="last_fix",
        translation_key="last_fix",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda asset: asset.fix_time,
    ),
    SpectreSensorDescription(
        key="tracker_battery_voltage",
        translation_key="tracker_battery_voltage",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfElectricPotential.VOLT,
        suggested_display_precision=1,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda asset: asset.battery_voltage,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SpectreConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the readings each asset has."""
    async_add_asset_entities(
        hass,
        entry,
        async_add_entities,
        Platform.SENSOR,
        SENSORS,
        lambda description, asset: description.value_fn(asset) is not None,
        SpectreSensor,
    )


class SpectreSensor(SpectreEntity, SensorEntity):
    """A reading."""

    entity_description: SpectreSensorDescription

    @property
    def native_value(self) -> str | float | date | datetime | None:
        """Return the reading."""
        return self.entity_description.value_fn(self.asset)
