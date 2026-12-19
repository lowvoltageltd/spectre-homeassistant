"""Fetches every asset in one request and shares it with the entities."""

from __future__ import annotations

from datetime import datetime, timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_API_KEY
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import (
    Asset,
    SpectreAuthError,
    SpectreClient,
    SpectreConnectionError,
    SpectreNotEntitledError,
    SpectreRateLimitError,
    SpectreScopeError,
)
from .const import (
    CONF_SCAN_INTERVAL_SECONDS,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    LOGGER,
    OUTAGE_GRACE,
)
from .selection import is_imported

type SpectreConfigEntry = ConfigEntry[SpectreCoordinator]


class SpectreCoordinator(DataUpdateCoordinator[dict[str, Asset]]):
    """Polls the assets the API key can see."""

    config_entry: SpectreConfigEntry

    def __init__(self, hass: HomeAssistant, entry: SpectreConfigEntry) -> None:
        """Initialise the coordinator."""
        super().__init__(
            hass,
            LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(
                seconds=entry.options.get(
                    CONF_SCAN_INTERVAL_SECONDS, DEFAULT_SCAN_INTERVAL
                )
            ),
            always_update=True,
        )
        self.client = SpectreClient(
            async_get_clientsession(hass), entry.data[CONF_API_KEY]
        )
        # Everything the key can see, for choosing from. `data` has only the
        # vehicles that were chosen.
        self.all_assets: dict[str, Asset] = {}
        self._last_fetch: datetime | None = None

    async def _async_update_data(self) -> dict[str, Asset]:
        """Fetch every asset."""
        try:
            assets = await self.client.async_get_assets()
        except SpectreAuthError as err:
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN, translation_key="invalid_auth"
            ) from err
        except SpectreScopeError as err:
            # Permissions are fixed when a key is made, so this needs a new key too.
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN, translation_key="missing_scope"
            ) from err
        except SpectreNotEntitledError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN, translation_key="not_entitled"
            ) from err
        except SpectreRateLimitError as err:
            if self._within_grace():
                LOGGER.debug("Keeping the last data: %s", err)
                return self.data
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="rate_limited",
                retry_after=err.retry_after,
            ) from err
        except SpectreConnectionError as err:
            if self._within_grace():
                LOGGER.debug("Keeping the last data: %s", err)
                return self.data
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="cannot_connect",
                translation_placeholders={"error": str(err)},
            ) from err

        self._last_fetch = dt_util.utcnow()
        self.all_assets = assets
        wanted = {
            asset_id: asset
            for asset_id, asset in assets.items()
            if is_imported(self.config_entry.options, asset_id)
        }
        self._update_devices(wanted)
        return wanted

    def _within_grace(self) -> bool:
        """Return True if the last data is recent enough to keep showing.

        One missed poll is always allowed, however long the interval is.
        """
        if self._last_fetch is None or not self.last_update_success:
            return False
        grace = max(OUTAGE_GRACE, 2 * (self.update_interval or timedelta()))
        return dt_util.utcnow() - self._last_fetch < grace

    def _update_devices(self, assets: dict[str, Asset]) -> None:
        """Carry a changed name, make or model over to the device page."""
        registry = dr.async_get(self.hass)
        for asset in assets.values():
            device = registry.async_get_device_by_identifier(
                (DOMAIN, asset.id), self.config_entry.entry_id
            )
            if device and (device.name, device.manufacturer, device.model) != (
                asset.name,
                asset.make,
                asset.model,
            ):
                registry.async_update_device(
                    device.id,
                    name=asset.name,
                    manufacturer=asset.make,
                    model=asset.model,
                )
