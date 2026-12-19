"""Set up Spectre GPS from the Home Assistant interface."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_API_KEY, UnitOfTime
from homeassistant.core import callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
import probatio

from .api import (
    Asset,
    SpectreAuthError,
    SpectreClient,
    SpectreError,
    SpectreNotEntitledError,
    SpectreScopeError,
)
from .const import (
    CONF_SCAN_INTERVAL_SECONDS,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    LOGGER,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
    PORTAL_URL,
)

KEY_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_API_KEY): TextSelector(
            TextSelectorConfig(
                type=TextSelectorType.PASSWORD, autocomplete="current-password"
            )
        )
    }
)
PLACEHOLDERS = {"api_settings_url": f"{PORTAL_URL}/settings/api"}


class SpectreConfigFlow(ConfigFlow, domain=DOMAIN):
    """Asks for an API key and checks it."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> SpectreOptionsFlow:
        """Return the options flow."""
        return SpectreOptionsFlow()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle a new setup."""
        errors: dict[str, str] = {}
        if user_input is not None:
            api_key = user_input[CONF_API_KEY].strip()
            self._async_abort_entries_match({CONF_API_KEY: api_key})
            assets = await self._async_check_key(api_key, errors)
            if assets is not None:
                # Another key for the same vehicles would clash with the
                # entities that are already there.
                if any(
                    assets.keys() & self._known_assets(entry)
                    for entry in self._async_current_entries()
                ):
                    return self.async_abort(reason="already_configured")
                return self.async_create_entry(
                    title="Spectre GPS", data={CONF_API_KEY: api_key}
                )
        return self._show_key_form("user", errors)

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Handle a key that stopped working."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for a replacement key."""
        return await self._async_replace_key(
            "reauth_confirm", self._get_reauth_entry, user_input
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Let the key be changed at any time."""
        return await self._async_replace_key(
            "reconfigure", self._get_reconfigure_entry, user_input
        )

    async def _async_replace_key(
        self,
        step_id: str,
        get_entry: Any,
        user_input: dict[str, Any] | None,
    ) -> ConfigFlowResult:
        """Swap the key of an existing entry."""
        errors: dict[str, str] = {}
        if user_input is not None:
            entry: ConfigEntry = get_entry()
            api_key = user_input[CONF_API_KEY].strip()
            assets = await self._async_check_key(api_key, errors)
            if assets is not None:
                known = self._known_assets(entry)
                if known and assets and not known & assets.keys():
                    errors["base"] = "wrong_account"
                elif any(
                    (assets.keys() - known) & self._known_assets(other)
                    for other in self._async_current_entries()
                    if other.entry_id != entry.entry_id
                ):
                    # It would add vehicles that another entry already has.
                    return self.async_abort(reason="already_configured")
                else:
                    return self.async_update_reload_and_abort(
                        entry, data_updates={CONF_API_KEY: api_key}
                    )
        return self._show_key_form(step_id, errors)

    def _show_key_form(self, step_id: str, errors: dict[str, str]) -> ConfigFlowResult:
        """Show the form with the key field."""
        return self.async_show_form(
            step_id=step_id,
            data_schema=KEY_SCHEMA,
            errors=errors,
            description_placeholders=PLACEHOLDERS,
        )

    async def _async_check_key(
        self, api_key: str, errors: dict[str, str]
    ) -> dict[str, Asset] | None:
        """Return the assets the key can see, or None with the error filled in."""
        client = SpectreClient(async_get_clientsession(self.hass), api_key)
        try:
            return await client.async_get_assets()
        except SpectreAuthError:
            errors["base"] = "invalid_auth"
        except SpectreScopeError:
            errors["base"] = "missing_scope"
        except SpectreNotEntitledError:
            errors["base"] = "not_entitled"
        except SpectreError:
            errors["base"] = "cannot_connect"
        except Exception:
            LOGGER.exception("Unexpected error while checking the API key")
            errors["base"] = "unknown"
        return None

    def _known_assets(self, entry: ConfigEntry) -> set[str]:
        """Return the ids of the assets an entry has devices for."""
        devices = dr.async_entries_for_config_entry(
            dr.async_get(self.hass), entry.entry_id
        )
        return {
            asset_id
            for device in devices
            for domain, asset_id in device.identifiers
            if domain == DOMAIN
        }


class SpectreOptionsFlow(OptionsFlowWithReload):
    """Sets how often to poll."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the options form."""
        if user_input is not None:
            return self.async_create_entry(
                data={
                    CONF_SCAN_INTERVAL_SECONDS: int(
                        user_input[CONF_SCAN_INTERVAL_SECONDS]
                    )
                }
            )
        return self.async_show_form(
            step_id="init",
            data_schema=probatio.Schema(
                {
                    probatio.Required(
                        CONF_SCAN_INTERVAL_SECONDS,
                        default=self.config_entry.options.get(
                            CONF_SCAN_INTERVAL_SECONDS, DEFAULT_SCAN_INTERVAL
                        ),
                    ): NumberSelector(
                        NumberSelectorConfig(
                            min=MIN_SCAN_INTERVAL,
                            max=MAX_SCAN_INTERVAL,
                            step=1,
                            mode=NumberSelectorMode.BOX,
                            unit_of_measurement=UnitOfTime.SECONDS,
                        )
                    )
                }
            ),
        )
