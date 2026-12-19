"""Constants for the Spectre GPS integration."""

from datetime import timedelta
import logging
from typing import Final

DOMAIN: Final = "spectre_gps"
LOGGER = logging.getLogger(__package__)

API_BASE_URL: Final = "https://app.spectre-gps.co.nz/api/public/v1"
PORTAL_URL: Final = "https://app.spectre-gps.co.nz"

CONF_SCAN_INTERVAL_SECONDS: Final = "scan_interval_seconds"
# Asset ids (selection.py says how the two work together).
CONF_INCLUDED: Final = "included_vehicles"
CONF_EXCLUDED: Final = "excluded_vehicles"
DEFAULT_SCAN_INTERVAL: Final = 60
MIN_SCAN_INTERVAL: Final = 15
MAX_SCAN_INTERVAL: Final = 3600

# A short outage keeps the last known data rather than turning every entity
# unavailable, so an automation on "arrived home" does not fire again when the
# connection comes back.
OUTAGE_GRACE: Final = timedelta(minutes=5)

# A moving vehicle reports far more often than this. A speed above zero on an
# older fix is the last thing heard before the tracker went quiet, not its speed.
MOVING_FIX_MAX_AGE: Final = timedelta(minutes=10)

CATEGORY_PERSON: Final = "person"
# The device models the API gives a driver's phone.
PHONE_MODELS: Final = frozenset({"iPhone", "Android"})
