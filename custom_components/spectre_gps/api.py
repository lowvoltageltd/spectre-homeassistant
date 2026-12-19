"""Client for the Spectre GPS customer API (read only)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime
from http import HTTPStatus
import math
import re
from typing import Any

from aiohttp import ClientError, ClientSession, ClientTimeout

from .const import API_BASE_URL, CATEGORY_PERSON, LOGGER, PHONE_MODELS

REQUEST_TIMEOUT = ClientTimeout(total=30)
_API_KEY_PATTERN = re.compile(r"spk_live_[0-9A-Za-z]+")


class SpectreError(Exception):
    """Base class for API errors."""


class SpectreConnectionError(SpectreError):
    """The API could not be reached, or did not answer properly."""


class SpectreRateLimitError(SpectreError):
    """Too many requests for this API key."""

    def __init__(self, retry_after: float) -> None:
        """Store how long to wait, in seconds."""
        super().__init__(f"Rate limited, retry after {retry_after:.0f} s")
        self.retry_after = retry_after


class SpectreAuthError(SpectreError):
    """The API key is wrong, revoked or expired."""


class SpectreScopeError(SpectreError):
    """The API key is valid but lacks the permission to read vehicles."""


class SpectreNotEntitledError(SpectreError):
    """The organisation does not have API access switched on."""


@dataclass(frozen=True, slots=True, kw_only=True)
class Asset:
    """One vehicle, machine or boat, with its latest reading.

    Every field except id and name is optional: the API leaves out what it does
    not know. Keyed by the asset id, which survives a change of tracker.
    """

    id: str
    name: str
    category: str | None = None
    make: str | None = None
    model: str | None = None
    registration: str | None = None
    status: str | None = None
    driver: str | None = None

    fix_time: datetime | None = None
    latitude: float | None = None
    longitude: float | None = None
    speed: float | None = None
    speed_limit: float | None = None
    heading: float | None = None
    odometer: float | None = None
    ignition: bool | None = None
    supply_voltage: float | None = None
    battery_voltage: float | None = None
    fuel_level: float | None = None

    wof_expiry: date | None = None
    registration_expiry: date | None = None
    next_service_date: date | None = None
    next_service_odometer: float | None = None
    ruc_meter: float | None = None
    ruc_licence_end: float | None = None
    ruc_remaining: float | None = None

    @property
    def label(self) -> str:
        """Return the name, with the plate to tell two similar ones apart."""
        if self.registration and self.registration not in self.name:
            return f"{self.name} ({self.registration})"
        return self.name

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> Asset | None:
        """Build an asset from the API's shape, or None if it is not usable."""
        asset_id = _text(data.get("id"))
        if asset_id is None:
            return None

        position = _section(data, "latest_position")
        compliance = _section(data, "compliance")
        ruc = _section(data, "ruc")

        latitude = _number(position.get("latitude"))
        longitude = _number(position.get("longitude"))
        if (
            latitude is None
            or longitude is None
            or not -90 <= latitude <= 90
            or not -180 <= longitude <= 180
        ):
            latitude = longitude = None

        ignition = position.get("ignition")
        device = _section(data, "device")
        status = _text(device.get("status"))
        if device.get("model") in PHONE_MODELS:
            # A driver's phone is standing in for a tracker. The API reports its
            # ignition as off and its connection as always online.
            ignition = status = None

        return cls(
            id=asset_id,
            name=_text(data.get("name")) or asset_id,
            category=_text(data.get("category")),
            make=_text(data.get("make")),
            model=_text(data.get("model")),
            registration=_text(data.get("registration_number")),
            status=status.lower() if status else None,
            driver=_text(_section(data, "default_driver").get("name")),
            fix_time=_timestamp(position.get("fix_time")),
            latitude=latitude,
            longitude=longitude,
            speed=_number(position.get("speed_kmh")),
            speed_limit=_number(data.get("speed_limit_kmh")),
            heading=_number(position.get("course")),
            # The API sends 0 when there is no odometer reading.
            odometer=_number(position.get("odometer_km")) or None,
            ignition=ignition if isinstance(ignition, bool) else None,
            supply_voltage=_number(position.get("power_v")),
            battery_voltage=_number(position.get("battery_v")),
            fuel_level=_number(position.get("fuel_level_pct")),
            wof_expiry=_date(compliance.get("wof_expiry_date")),
            registration_expiry=_date(compliance.get("rego_expiry_date")),
            next_service_date=_date(compliance.get("next_service_date")),
            next_service_odometer=_number(compliance.get("next_service_odometer_km")),
            ruc_meter=_number(ruc.get("meter_km")),
            ruc_licence_end=_number(ruc.get("licence_end_km")),
            ruc_remaining=_number(ruc.get("remaining_km")),
        )


class SpectreClient:
    """Reads the customer API with one API key."""

    def __init__(self, session: ClientSession, api_key: str) -> None:
        """Initialise the client."""
        self._session = session
        self._api_key = api_key

    async def async_get_assets(self) -> dict[str, Asset]:
        """Return every asset the key can see, keyed by asset id."""
        body = await self._async_get("/assets")
        rows = body.get("data")
        if not isinstance(rows, list):
            raise SpectreConnectionError("Unexpected answer: no list of assets")

        assets: dict[str, Asset] = {}
        for row in rows:
            asset = Asset.from_api(row) if isinstance(row, dict) else None
            if asset is None:
                LOGGER.debug("Skipped an asset without an id")
                continue
            # A driver's phone that is not in use. The portal does not show
            # these either. While it is tracking a vehicle, the API lists it as
            # that vehicle.
            if asset.category == CATEGORY_PERSON:
                continue
            # A vehicle can be listed twice while a driver's phone also reports
            # for it. The newer fix is where it is.
            if (other := assets.get(asset.id)) and _is_newer(other, asset):
                continue
            assets[asset.id] = asset
        return assets

    async def _async_get(self, path: str) -> dict[str, Any]:
        """GET a path and return the JSON object, or raise a SpectreError."""
        # Anything that is not a key must not leave this machine, and would
        # not be a valid header.
        if not _API_KEY_PATTERN.fullmatch(self._api_key):
            raise SpectreAuthError("Not a Spectre API key")

        try:
            async with self._session.get(
                f"{API_BASE_URL}{path}",
                headers={
                    "Authorization": f"Bearer {self._api_key}",
                    "Accept": "application/json",
                },
                timeout=REQUEST_TIMEOUT,
                allow_redirects=False,
            ) as response:
                status = response.status
                retry_after = response.headers.get("Retry-After")
                try:
                    body = await response.json(content_type=None)
                except ValueError:
                    body = None
        except (ClientError, TimeoutError) as err:
            raise SpectreConnectionError(
                f"Could not reach Spectre: {type(err).__name__}"
            ) from err

        if status == HTTPStatus.OK and isinstance(body, dict):
            return body

        # Only Spectre's own error codes say anything about the key. A bare 401
        # or 403 comes from something in between, such as a proxy.
        error = _section(body, "error") if isinstance(body, dict) else {}
        match error.get("code"):
            case "unauthorized":
                raise SpectreAuthError("API key refused")
            case "forbidden":
                raise SpectreScopeError("API key cannot read assets")
            case "not_entitled":
                raise SpectreNotEntitledError("API access is not switched on")
        if status == HTTPStatus.TOO_MANY_REQUESTS:
            raise SpectreRateLimitError(_retry_after(retry_after))
        raise SpectreConnectionError(f"Unexpected answer: HTTP {status}")


def _is_newer(first: Asset, second: Asset) -> bool:
    """Return True if the first asset's fix is newer than the second's."""
    if second.fix_time is None:
        return True
    return first.fix_time is not None and first.fix_time > second.fix_time


def _retry_after(value: str | None) -> float:
    """Seconds to wait, from a Retry-After header, between 1 s and 1 hour."""
    try:
        seconds = float(value or 60)
    except ValueError:
        seconds = 60
    return min(max(seconds, 1), 3600) if math.isfinite(seconds) else 60


def _section(data: dict[str, Any], key: str) -> dict[str, Any]:
    """Return a nested object, or an empty one if it is absent."""
    value = data.get(key)
    return value if isinstance(value, dict) else {}


def _text(value: Any) -> str | None:
    """Return a non-blank string, or None."""
    return value.strip() or None if isinstance(value, str) else None


def _number(value: Any) -> float | None:
    """Return a finite number, or None."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return value if math.isfinite(value) else None


def _timestamp(value: Any) -> datetime | None:
    """Return a timezone-aware time from an ISO 8601 string, or None."""
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _date(value: Any) -> date | None:
    """Return a date from a YYYY-MM-DD string, or None."""
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None
