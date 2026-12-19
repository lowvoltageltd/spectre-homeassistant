"""Set up Spectre GPS from the Home Assistant interface."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigEntryState,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_API_KEY, UnitOfTime
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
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
from .selection import (
    adds_new,
    chosen_assets,
    is_imported,
    selection_options,
    vehicle_selector,
)

# Form fields. What is stored is worked out from them (selection.py).
FIELD_VEHICLES = "vehicles"
FIELD_ADD_NEW = "add_new_vehicles"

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


def _device_names(hass: HomeAssistant, entry: ConfigEntry) -> dict[str, str]:
    """Return the names of the assets an entry has devices for, by id."""
    return {
        asset_id: device.name or asset_id
        for device in dr.async_entries_for_config_entry(
            dr.async_get(hass), entry.entry_id
        )
        for domain, asset_id in device.identifiers
        if domain == DOMAIN
    }


class SpectreConfigFlow(ConfigFlow, domain=DOMAIN):
    """Asks for an API key and checks it."""

    VERSION = 1

    _api_key: str
    _assets: dict[str, Asset]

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
                    assets.keys() & _device_names(self.hass, entry).keys()
                    for entry in self._async_current_entries()
                ):
                    return self.async_abort(reason="already_configured")
                self._api_key = api_key
                self._assets = assets
                if len(assets) > 1:
                    return await self.async_step_vehicles()
                return self._create_entry({})
        return self._show_key_form("user", errors)

    async def async_step_vehicles(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask whether to bring in every vehicle."""
        return self.async_show_menu(
            step_id="vehicles", menu_options=["all_vehicles", "choose_vehicles"]
        )

    async def async_step_all_vehicles(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Bring in every vehicle, and new ones as they appear."""
        return self._create_entry({})

    async def async_step_choose_vehicles(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose which vehicles to bring in.

        Nothing is ticked to begin with, so that picking two out of sixty does
        not mean unticking the rest.
        """
        errors: dict[str, str] = {}
        if user_input is not None:
            if user_input[FIELD_VEHICLES]:
                return self._create_entry(
                    selection_options(
                        {},
                        self._assets.keys(),
                        set(user_input[FIELD_VEHICLES]),
                        user_input[FIELD_ADD_NEW],
                    )
                )
            errors["base"] = "no_vehicles"
        names = {asset.id: asset.label for asset in self._assets.values()}
        return self.async_show_form(
            step_id="choose_vehicles",
            data_schema=probatio.Schema(
                {
                    probatio.Required(FIELD_VEHICLES, default=[]): vehicle_selector(
                        names
                    ),
                    probatio.Required(FIELD_ADD_NEW, default=False): BooleanSelector(),
                }
            ),
            errors=errors,
        )

    def _create_entry(self, options: dict[str, Any]) -> ConfigFlowResult:
        """Finish the setup."""
        return self.async_create_entry(
            title="Spectre GPS", data={CONF_API_KEY: self._api_key}, options=options
        )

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
                known = _device_names(self.hass, entry).keys()
                # An unticked vehicle has no device, but still shows that the
                # key is for the same organisation.
                same_account = known | chosen_assets(entry.options)
                wanted = {a for a in assets if is_imported(entry.options, a)}
                if same_account and assets and not same_account & assets.keys():
                    errors["base"] = "wrong_account"
                elif any(
                    (wanted - known) & _device_names(self.hass, other).keys()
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


class SpectreOptionsFlow(OptionsFlowWithReload):
    """Sets which vehicles to bring in, and how often to poll."""

    _names: dict[str, str]

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the options form."""
        options = self.config_entry.options
        if user_input is not None:
            return self.async_create_entry(
                data={
                    CONF_SCAN_INTERVAL_SECONDS: int(
                        user_input[CONF_SCAN_INTERVAL_SECONDS]
                    ),
                    **selection_options(
                        options,
                        # As they were shown: one that appeared since then was
                        # not turned down.
                        self._names.keys(),
                        set(user_input[FIELD_VEHICLES]),
                        user_input[FIELD_ADD_NEW],
                    ),
                }
            )
        self._names = self._vehicle_names()
        return self.async_show_form(
            step_id="init",
            data_schema=probatio.Schema(
                {
                    probatio.Required(
                        FIELD_VEHICLES,
                        default=[a for a in self._names if is_imported(options, a)],
                    ): vehicle_selector(self._names),
                    probatio.Required(
                        FIELD_ADD_NEW, default=adds_new(options)
                    ): BooleanSelector(),
                    probatio.Required(
                        CONF_SCAN_INTERVAL_SECONDS,
                        default=options.get(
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
                    ),
                }
            ),
        )

    def _vehicle_names(self) -> dict[str, str]:
        """Return the vehicles to choose from, by asset id.

        Those with a device are included even if Spectre does not list them at
        the moment, so they can be removed here too. Those that another entry
        has are left out, because a vehicle can only be set up once.
        """
        entry = self.config_entry
        names = _device_names(self.hass, entry)
        if entry.state is ConfigEntryState.LOADED:
            taken = {
                asset_id
                for other in self.hass.config_entries.async_entries(DOMAIN)
                if other.entry_id != entry.entry_id
                for asset_id in _device_names(self.hass, other)
                if asset_id not in names
            }
            names |= {
                a.id: a.label
                for a in entry.runtime_data.all_assets.values()
                if a.id not in taken
            }
        return names
