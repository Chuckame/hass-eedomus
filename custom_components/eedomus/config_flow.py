"""Config flow for eedomus integration.

Detailed parameter documentation is available in docs/OPTIONS_DOCUMENTATION.md
"""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntry, ConfigFlow, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    AreaSelector,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .const import (
    CONF_API_HOST,
    CONF_API_PROXY_DISABLE_SECURITY,
    CONF_API_SECRET,
    CONF_API_USER,
    CONF_ENABLE_API_EEDOMUS,
    CONF_ENABLE_API_PROXY,
    CONF_ENABLE_HISTORY,
    CONF_ENABLE_SET_VALUE_RETRY,
    CONF_ENABLE_WEBHOOK,
    CONF_HISTORY_API_HOST,
    CONF_HTTP_REQUEST_TIMEOUT,
    CONF_MAX_CONCURRENT_REQUESTS,
    CONF_MIN_REQUEST_DELAY,
    CONF_PHP_FALLBACK_ENABLED,
    CONF_PHP_FALLBACK_SCRIPT_NAME,
    CONF_PHP_FALLBACK_TIMEOUT,
    CONF_REMOVE_ENTITIES,
    CONF_ROOM_AREAS,
    COORDINATOR,
    DEFAULT_API_HOST,
    DEFAULT_API_PROXY_DISABLE_SECURITY,
    DEFAULT_API_SECRET,
    DEFAULT_API_USER,
    DEFAULT_CONF_ENABLE_API_EEDOMUS,
    DEFAULT_CONF_ENABLE_API_PROXY,
    DEFAULT_CONF_ENABLE_HISTORY,
    DEFAULT_ENABLE_SET_VALUE_RETRY,
    DEFAULT_ENABLE_WEBHOOK,
    DEFAULT_HTTP_REQUEST_TIMEOUT,
    DEFAULT_MAX_CONCURRENT_REQUESTS,
    DEFAULT_MIN_REQUEST_DELAY,
    DEFAULT_PHP_FALLBACK_ENABLED,
    DEFAULT_PHP_FALLBACK_SCRIPT_NAME,
    DEFAULT_PHP_FALLBACK_TIMEOUT,
    DEFAULT_REMOVE_ENTITIES,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    MIN_SCAN_INTERVAL,
)
from .eedomus_client import EedomusClient, is_auth_error
from .entity import _get_config_value
from .log import get_logger

# Import the options flow handler for the async_get_options_flow method
from .options_flow import EedomusOptionsFlow
from .room_areas import (
    async_move_devices,
    box_rooms,
    room_areas,
    room_fields,
    target_area_id,
)

# The connection modes explanation is user-facing text: it ships as the
# config.step.user.description translation (strings.json + translations/),
# not as a hardcoded placeholder string.

_LOGGER = get_logger(__name__)

# Configuration constants
CONF_SCAN_INTERVAL = "scan_interval"


class EedomusConnectionTestError(Exception):
    """API Eedomus connection test failed (config.error.cannot_connect)."""


class EedomusInvalidAuthError(EedomusConnectionTestError):
    """The box rejected the API credentials (config.error.invalid_auth)."""


class EedomusValidationError(Exception):
    """Validation failure carrying its config.error.* translation key.

    Deliberately NOT a vol.Invalid subclass: a voluptuous except
    clause reordered above the dedicated handler would silently
    degrade every keyed error to the generic "unknown".

    The raw English message stays in the logs; the form only ever
    shows the error_key, resolved against the config.error section of
    the translation trees (strings.json + translations/) and rendered
    on error_field ("base" when the error is not field-specific).
    """

    def __init__(self, message: str, error_key: str, error_field: str = "base") -> None:
        """Keep the raw message for logs; the key and field for the form."""
        super().__init__(message)
        self.error_key = error_key
        self.error_field = error_field


STEP_USER_DATA_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_API_HOST, default=DEFAULT_API_HOST): str,
        vol.Optional(CONF_HISTORY_API_HOST, default=""): str,
        vol.Required(
            CONF_ENABLE_API_EEDOMUS, default=DEFAULT_CONF_ENABLE_API_EEDOMUS
        ): bool,
        vol.Required(
            CONF_ENABLE_API_PROXY, default=DEFAULT_CONF_ENABLE_API_PROXY
        ): bool,
        vol.Optional(CONF_API_USER, default=DEFAULT_API_USER or ""): str,
        vol.Optional(CONF_API_SECRET, default=DEFAULT_API_SECRET or ""): str,
        vol.Optional(CONF_SCAN_INTERVAL, default=DEFAULT_SCAN_INTERVAL): int,
        vol.Optional(CONF_ENABLE_HISTORY, default=DEFAULT_CONF_ENABLE_HISTORY): bool,
        vol.Optional(
            CONF_HTTP_REQUEST_TIMEOUT, default=DEFAULT_HTTP_REQUEST_TIMEOUT
        ): int,
        vol.Optional(
            CONF_MAX_CONCURRENT_REQUESTS, default=DEFAULT_MAX_CONCURRENT_REQUESTS
        ): int,
        vol.Optional(CONF_MIN_REQUEST_DELAY, default=DEFAULT_MIN_REQUEST_DELAY): float,
        vol.Optional(
            CONF_ENABLE_SET_VALUE_RETRY, default=DEFAULT_ENABLE_SET_VALUE_RETRY
        ): bool,
        vol.Optional("max_retries", default=3): int,
        vol.Optional(CONF_ENABLE_WEBHOOK, default=DEFAULT_ENABLE_WEBHOOK): bool,
        vol.Optional(
            CONF_API_PROXY_DISABLE_SECURITY, default=DEFAULT_API_PROXY_DISABLE_SECURITY
        ): bool,
        vol.Optional(
            CONF_PHP_FALLBACK_ENABLED, default=DEFAULT_PHP_FALLBACK_ENABLED
        ): bool,
        vol.Optional(
            CONF_PHP_FALLBACK_SCRIPT_NAME, default=DEFAULT_PHP_FALLBACK_SCRIPT_NAME
        ): str,
        vol.Optional(
            CONF_PHP_FALLBACK_TIMEOUT, default=DEFAULT_PHP_FALLBACK_TIMEOUT
        ): int,
    }
)

_SECRET_SELECTOR = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))

# The current values are suggested, not set as defaults: a default would come
# back when the user empties the field. The stored secret is never displayed.
STEP_RECONFIGURE_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_API_HOST): str,
        vol.Optional(CONF_HISTORY_API_HOST): str,
        vol.Optional(CONF_API_USER): str,
        vol.Optional(CONF_API_SECRET): _SECRET_SELECTOR,
        vol.Required(CONF_ENABLE_API_EEDOMUS): bool,
        vol.Required(CONF_ENABLE_API_PROXY): bool,
    }
)

STEP_REAUTH_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_API_USER): str,
        vol.Required(CONF_API_SECRET): _SECRET_SELECTOR,
    }
)


class EedomusConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for eedomus."""

    VERSION = 5

    def __init__(self):
        """Initialize the config flow."""
        # Client of the checked settings, None in push-only mode
        self._client: EedomusClient | None = None
        # Entry to create (config flow) or settings to save (reconfigure)
        self._data: dict[str, Any] = {}
        self._reconfigure_entry: ConfigEntry | None = None
        self._title = ""
        # Peripherals of the box and the rooms step fields, {field: room_id}
        self._peripherals: dict[str, dict[str, Any]] = {}
        self._fields: dict[str, str] = {}

    async def async_step_user(self, user_input=None):
        """Handle the initial step."""
        if user_input is None:
            _LOGGER.info(
                "Starting eedomus config flow - showing simplified single-screen form"
            )
            return self.async_show_form(
                step_id="user",
                data_schema=STEP_USER_DATA_SCHEMA,
            )

        user_show = user_input.copy()
        user_show["api_secret"] = "********"
        _LOGGER.info("Config flow received user input: %s", user_show)
        _LOGGER.debug("Full user input details: %s", user_show)

        # Log which modes are selected
        api_eedomus_enabled = user_input.get(
            CONF_ENABLE_API_EEDOMUS, DEFAULT_CONF_ENABLE_API_EEDOMUS
        )
        api_proxy_enabled = user_input.get(
            CONF_ENABLE_API_PROXY, DEFAULT_CONF_ENABLE_API_PROXY
        )
        _LOGGER.info(
            "Selected modes - API Eedomus: %s, API Proxy: %s",
            api_eedomus_enabled,
            api_proxy_enabled,
        )

        # Validate the input
        try:
            info = await self.validate_input(user_input)
        except EedomusConnectionTestError:
            # Translated error key: config.error.cannot_connect
            errors = {"base": "cannot_connect"}
        except EedomusValidationError as err:
            # Keyed, field-scoped error: config.error.<error_key> is
            # rendered on <error_field> ("base" for form-level errors).
            errors = {err.error_field: err.error_key}
            _LOGGER.error("Validation error: %s", str(err))
        except vol.Invalid as err:
            # Defensive fallback: a voluptuous failure raised inside
            # validate_input (STEP_USER_DATA_SCHEMA is never applied to
            # user_input here) renders the generic translated key
            # (config.error.unknown); the raw message stays in the logs.
            errors = {"base": "unknown"}
            _LOGGER.error("Validation error: %s", str(err))
        except Exception:  # pylint: disable=broad-except
            _LOGGER.exception("Unexpected exception during validation")
            errors = {"base": "unknown"}
        else:
            _LOGGER.info("Configuration validation successful")
            self._data = user_input
            self._title = info["title"]
            return await self.async_step_rooms()

        return self.async_show_form(
            step_id="user",
            data_schema=STEP_USER_DATA_SCHEMA,
            errors=errors,
        )

    async def validate_input(self, data: dict[str, Any]) -> dict[str, Any]:
        """Validate the user input allows us to connect."""
        _LOGGER.info("Starting input validation for eedomus configuration")

        # Validate scan interval (validate even outside API Eedomus mode)
        scan_interval = data.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
        if scan_interval < MIN_SCAN_INTERVAL:
            raise EedomusValidationError(
                f"Scan interval must be at least {MIN_SCAN_INTERVAL} seconds",
                error_key="invalid_scan_interval",
                error_field=CONF_SCAN_INTERVAL,
            )

        # Validate HTTP request timeout
        http_request_timeout = data.get(
            CONF_HTTP_REQUEST_TIMEOUT, DEFAULT_HTTP_REQUEST_TIMEOUT
        )
        if http_request_timeout < 5 or http_request_timeout > 120:
            raise EedomusValidationError(
                "HTTP request timeout must be between 5 and 120 seconds",
                error_key="invalid_http_timeout",
                error_field=CONF_HTTP_REQUEST_TIMEOUT,
            )

        # Validate rate limiting settings
        max_concurrent_requests = data.get(
            CONF_MAX_CONCURRENT_REQUESTS, DEFAULT_MAX_CONCURRENT_REQUESTS
        )
        if max_concurrent_requests < 1 or max_concurrent_requests > 20:
            raise EedomusValidationError(
                "Max concurrent requests must be between 1 and 20",
                error_key="invalid_max_concurrent_requests",
                error_field=CONF_MAX_CONCURRENT_REQUESTS,
            )

        min_request_delay = data.get(CONF_MIN_REQUEST_DELAY, DEFAULT_MIN_REQUEST_DELAY)
        if min_request_delay < 0.1 or min_request_delay > 5.0:
            raise EedomusValidationError(
                "Minimum request delay must be between 0.1 and 5.0 seconds",
                error_key="invalid_min_request_delay",
                error_field=CONF_MIN_REQUEST_DELAY,
            )

        self._client = await self._async_validate_connection(data)

        # Generate appropriate title based on enabled modes
        modes = []
        if data.get(CONF_ENABLE_API_EEDOMUS, DEFAULT_CONF_ENABLE_API_EEDOMUS):
            modes.append("Eedomus API")
        if data.get(CONF_ENABLE_API_PROXY, DEFAULT_CONF_ENABLE_API_PROXY):
            modes.append("Proxy")

        return {"title": f"Eedomus ({data[CONF_API_HOST]}) - {' + '.join(modes)} Mode"}

    async def _async_validate_connection(
        self, data: dict[str, Any]
    ) -> EedomusClient | None:
        """Validate the connection settings and test them on the box.

        Returns the client, None in push-only mode (nothing to connect to).
        """
        # Basic validation - API host is always required
        if not data[CONF_API_HOST] or not data[CONF_API_HOST].strip():
            _LOGGER.error("Validation failed: API host is empty")
            raise EedomusValidationError(
                "API host cannot be empty",
                error_key="empty_api_host",
                error_field=CONF_API_HOST,
            )

        # Check which modes are enabled
        api_eedomus_enabled = data.get(
            CONF_ENABLE_API_EEDOMUS, DEFAULT_CONF_ENABLE_API_EEDOMUS
        )
        api_proxy_enabled = data.get(
            CONF_ENABLE_API_PROXY, DEFAULT_CONF_ENABLE_API_PROXY
        )

        _LOGGER.info(
            "Validating configuration - API Eedomus: %s, API Proxy: %s",
            api_eedomus_enabled,
            api_proxy_enabled,
        )

        client = None

        # Validate API Eedomus mode requirements
        if api_eedomus_enabled:
            # API Eedomus mode requires credentials
            if not data.get(CONF_API_USER) or not data[CONF_API_USER].strip():
                raise EedomusValidationError(
                    "API user is required when API Eedomus mode is enabled",
                    error_key="missing_api_user",
                    error_field=CONF_API_USER,
                )

            if not data.get(CONF_API_SECRET) or not data[CONF_API_SECRET].strip():
                raise EedomusValidationError(
                    "API secret is required when API Eedomus mode is enabled",
                    error_key="missing_api_secret",
                    error_field=CONF_API_SECRET,
                )

            client = self._create_client(data)
            try:
                response = await client.auth_test()
            except Exception as e:
                _LOGGER.error("API Eedomus connection test failed: %s", str(e))
                raise EedomusConnectionTestError() from e
            self._check_response(response)
            _LOGGER.info("API Eedomus connection test successful")

        # API Proxy mode validation
        if api_proxy_enabled:
            _LOGGER.info(
                "API Proxy mode enabled - webhook registration will be attempted"
            )
            # For proxy mode, we just need to ensure the host is valid
            # No connection test needed as webhooks are passive

        # Check if at least one mode is enabled
        if not api_eedomus_enabled and not api_proxy_enabled:
            raise EedomusValidationError(
                "At least one connection mode (API Eedomus or API Proxy) "
                "must be enabled",
                error_key="no_mode_enabled",
            )

        return client

    @staticmethod
    def _check_response(response: dict[str, Any] | None) -> None:
        """Raise when the box did not accept a request of the connection test."""
        if is_auth_error(response):
            _LOGGER.error("The eedomus box rejected the API credentials")
            raise EedomusInvalidAuthError()
        if not response or response.get("success", 0) != 1:
            _LOGGER.error(
                "Cannot connect to eedomus API - please check your credentials and host"
            )
            raise EedomusConnectionTestError()

    def _create_client(self, data: dict[str, Any]) -> EedomusClient:
        """Create an API client from settings which are not saved yet."""
        return EedomusClient(
            session=async_get_clientsession(self.hass),
            config_entry=ConfigEntry(
                version=1,
                domain=DOMAIN,
                title=data[CONF_API_HOST],
                data={
                    "api_host": data[CONF_API_HOST],
                    "api_user": data[CONF_API_USER],
                    "api_secret": data[CONF_API_SECRET],
                    # Optional history endpoint override (empty =
                    # eedomus cloud); the E2E-sim strate's
                    # simulated box fills it through this flow.
                    CONF_HISTORY_API_HOST: data.get(CONF_HISTORY_API_HOST, ""),
                    CONF_ENABLE_HISTORY: data.get(CONF_ENABLE_HISTORY, False),
                    CONF_SCAN_INTERVAL: data.get(
                        CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL
                    ),
                    CONF_HTTP_REQUEST_TIMEOUT: data.get(
                        CONF_HTTP_REQUEST_TIMEOUT, DEFAULT_HTTP_REQUEST_TIMEOUT
                    ),
                    CONF_ENABLE_API_EEDOMUS: data.get(
                        CONF_ENABLE_API_EEDOMUS, DEFAULT_CONF_ENABLE_API_EEDOMUS
                    ),
                    CONF_ENABLE_API_PROXY: data.get(
                        CONF_ENABLE_API_PROXY, DEFAULT_CONF_ENABLE_API_PROXY
                    ),
                    CONF_ENABLE_SET_VALUE_RETRY: data.get(
                        CONF_ENABLE_SET_VALUE_RETRY, DEFAULT_ENABLE_SET_VALUE_RETRY
                    ),
                    CONF_API_PROXY_DISABLE_SECURITY: data.get(
                        CONF_API_PROXY_DISABLE_SECURITY,
                        DEFAULT_API_PROXY_DISABLE_SECURITY,
                    ),
                },
                source="user",
                unique_id=f"eedomus_{data[CONF_API_HOST]}",
                discovery_keys=None,
                minor_version=None,
                options={
                    CONF_PHP_FALLBACK_ENABLED: data.get(
                        CONF_PHP_FALLBACK_ENABLED, DEFAULT_PHP_FALLBACK_ENABLED
                    ),
                    CONF_PHP_FALLBACK_SCRIPT_NAME: data.get(
                        CONF_PHP_FALLBACK_SCRIPT_NAME,
                        DEFAULT_PHP_FALLBACK_SCRIPT_NAME,
                    ),
                    CONF_PHP_FALLBACK_TIMEOUT: data.get(
                        CONF_PHP_FALLBACK_TIMEOUT, DEFAULT_PHP_FALLBACK_TIMEOUT
                    ),
                },
                subentries_data=None,
            ),
        )

    async def async_step_reconfigure(self, user_input=None):
        """Change the connection settings of an existing entry."""
        entry = self._get_reconfigure_entry()
        errors = {}
        if user_input is not None:
            # The frontend leaves the emptied fields out of the input
            settings = {
                CONF_HISTORY_API_HOST: "",
                CONF_API_USER: "",
                **user_input,
                CONF_API_HOST: user_input[CONF_API_HOST].strip(),
                # An empty secret keeps the current one
                CONF_API_SECRET: user_input.get(CONF_API_SECRET)
                or _get_config_value(entry, CONF_API_SECRET, ""),
            }
            errors = await self._async_check_settings(entry, settings)
            if not errors:
                self._data = settings
                self._reconfigure_entry = entry
                return await self.async_step_rooms()

        suggested = user_input or {
            CONF_API_HOST: _get_config_value(entry, CONF_API_HOST, ""),
            CONF_HISTORY_API_HOST: _get_config_value(entry, CONF_HISTORY_API_HOST, ""),
            CONF_API_USER: _get_config_value(entry, CONF_API_USER, ""),
            CONF_ENABLE_API_EEDOMUS: _get_config_value(
                entry, CONF_ENABLE_API_EEDOMUS, DEFAULT_CONF_ENABLE_API_EEDOMUS
            ),
            CONF_ENABLE_API_PROXY: _get_config_value(
                entry, CONF_ENABLE_API_PROXY, DEFAULT_CONF_ENABLE_API_PROXY
            ),
        }
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                STEP_RECONFIGURE_SCHEMA, suggested
            ),
            errors=errors,
        )

    async def async_step_rooms(self, user_input=None):
        """Choose the Home Assistant area of each eedomus room.

        Skipped when the box gives no room (push-only mode, failed request):
        the mapping is then left as it is.
        """
        entry = self._reconfigure_entry
        if user_input is None:
            rooms = box_rooms(await self._async_box_peripherals())
            if not rooms:
                return self._async_finish(entry, None)
            self._fields = room_fields(rooms)
            schema = {}
            for field, room_id in self._fields.items():
                area_id = self._current_area_id(entry, room_id, rooms[room_id])
                schema[
                    vol.Optional(
                        field,
                        description={"suggested_value": area_id} if area_id else None,
                    )
                ] = AreaSelector()
            return self.async_show_form(step_id="rooms", data_schema=vol.Schema(schema))

        mapping = {
            room_id: user_input[field]
            for field, room_id in self._fields.items()
            if user_input.get(field)
        }
        return self._async_finish(entry, mapping)

    async def _async_box_peripherals(self) -> list[dict[str, Any]]:
        """Return the peripherals of the box; none when they cannot be read."""
        if self._client is None:
            return []
        try:
            response = await self._client.get_periph_list()
        except Exception as err:  # pylint: disable=broad-except
            _LOGGER.warning("Cannot read the rooms of the box: %s", err)
            return []
        body = (response or {}).get("body") if isinstance(response, dict) else None
        if not isinstance(body, list):
            _LOGGER.warning("Cannot read the rooms of the box")
            return []
        peripherals = [periph for periph in body if isinstance(periph, dict)]
        self._peripherals = {
            str(periph.get("periph_id")): periph for periph in peripherals
        }
        return peripherals

    def _current_area_id(
        self, entry: ConfigEntry | None, room_id: str, name: str
    ) -> str | None:
        """Return the area a room goes to today, suggested in the form."""
        if entry is not None:
            return target_area_id(self.hass, entry, room_areas(entry), room_id, name)
        # A new entry creates the areas named after the rooms by default
        area = ar.async_get(self.hass).async_get_area_by_name(name)
        return area.id if area else None

    @callback
    def _async_finish(self, entry: ConfigEntry | None, mapping: dict[str, str] | None):
        """Create the entry, or save the reconfiguration, with the mapping."""
        options = {} if mapping is None else {CONF_ROOM_AREAS: mapping}
        if entry is None:
            _LOGGER.info("Creating the eedomus entry")
            return self.async_create_entry(
                title=self._title, data=self._data, options=options
            )
        if mapping is not None:
            async_move_devices(self.hass, entry, self._peripherals, mapping)
        return self._async_save_settings(
            entry, self._data, reason="reconfigure_successful", options=options
        )

    async def async_step_reauth(self, entry_data):
        """Ask for new credentials: the box rejected the current ones."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input=None):
        """Handle the new credentials."""
        entry = self._get_reauth_entry()
        errors = {}
        if user_input is not None:
            errors = await self._async_check_settings(entry, user_input)
            if not errors:
                return self._async_save_settings(
                    entry, user_input, reason="reauth_successful"
                )

        suggested = user_input or {
            CONF_API_USER: _get_config_value(entry, CONF_API_USER, "")
        }
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=self.add_suggested_values_to_schema(
                STEP_REAUTH_SCHEMA, suggested
            ),
            errors=errors,
        )

    async def _async_check_settings(
        self, entry: ConfigEntry, settings: dict[str, Any]
    ) -> dict[str, str]:
        """Check new settings of an existing entry; return the form errors."""
        errors = {}
        try:
            client = self._client = await self._async_validate_connection(
                {**entry.data, **entry.options, **settings}
            )
            if client is not None:
                await self._async_check_same_box(entry, client)
        except EedomusInvalidAuthError:
            errors = {"base": "invalid_auth"}
        except EedomusConnectionTestError:
            errors = {"base": "cannot_connect"}
        except EedomusValidationError as err:
            _LOGGER.error("Validation error: %s", err)
            errors = {err.error_field: err.error_key}
        except Exception:  # pylint: disable=broad-except
            _LOGGER.exception("Unexpected exception during validation")
            errors = {"base": "unknown"}
        return errors

    async def _async_check_same_box(
        self, entry: ConfigEntry, client: EedomusClient
    ) -> None:
        """Refuse a box which is not the one of the entry.

        The eedomus API has no box identifier: a box none of whose peripherals
        is known to the entry is another one.
        """
        known_ids = self._known_periph_ids(entry)
        if not known_ids:
            return
        response = await client.get_periph_list()
        self._check_response(response)
        if known_ids.isdisjoint(
            str(periph.get("periph_id")) for periph in response["body"]
        ):
            raise EedomusValidationError(
                "None of the peripherals of this entry is on the box",
                error_key="different_box",
            )

    def _known_periph_ids(self, entry: ConfigEntry) -> set[str]:
        """Return the peripherals of an entry: last refresh and entities."""
        entry_data = self.hass.data.get(DOMAIN, {}).get(entry.entry_id, {})
        coordinator = entry_data.get(COORDINATOR)
        known_ids = set(coordinator.data or {}) if coordinator else set()
        # unique_id: <entry_id>_<periph_id>[suffix]
        prefix = f"{entry.entry_id}_"
        for entity in er.async_entries_for_config_entry(
            er.async_get(self.hass), entry.entry_id
        ):
            if entity.unique_id.startswith(prefix):
                known_ids.add(entity.unique_id[len(prefix) :].split("_")[0])
        # Leave out what is not a peripheral (box diagnostic sensors...)
        return {periph_id for periph_id in known_ids if periph_id.isdigit()}

    @callback
    def _async_save_settings(
        self,
        entry: ConfigEntry,
        settings: dict[str, Any],
        reason: str,
        options: dict[str, Any] | None = None,
    ):
        """Save new settings (and options) into an existing entry, reload once."""
        changed = self.hass.config_entries.async_update_entry(
            entry,
            data={**entry.data, **settings},
            # Options win over data: one left there would hide the new setting
            options={k: v for k, v in entry.options.items() if k not in settings}
            | (options or {}),
        )
        # The update listener already reloads a loaded entry that changes. It
        # is not there when the setup failed, and not called when the same
        # values are submitted again.
        if not (changed and entry.update_listeners):
            self.hass.config_entries.async_schedule_reload(entry.entry_id)
        return self.async_abort(reason=reason)

    async def async_step_uninstall(self, user_input=None):
        """Handle the uninstall step."""
        if user_input is None:
            # The warning text ships as the config.step.uninstall
            # description translation (strings.json + translations/).
            return self.async_show_form(
                step_id="uninstall",
                data_schema=vol.Schema(
                    {
                        vol.Optional(
                            CONF_REMOVE_ENTITIES, default=DEFAULT_REMOVE_ENTITIES
                        ): bool,
                    }
                ),
            )

        # If user confirms uninstallation
        remove_entities = user_input.get(CONF_REMOVE_ENTITIES, DEFAULT_REMOVE_ENTITIES)

        # Store the uninstallation options in the config entry
        self.hass.config_entries.async_update_entry(
            self.config_entry,
            options={
                **self.config_entry.options,
                CONF_REMOVE_ENTITIES: remove_entities,
            },
        )

        # Proceed with uninstallation
        return await self.async_step_remove()

    async def async_step_remove(self, user_input=None):
        """Handle the removal of the config entry."""
        # Get the remove_entities option from the config entry
        remove_entities = _get_config_value(
            self.config_entry, CONF_REMOVE_ENTITIES, DEFAULT_REMOVE_ENTITIES
        )

        if remove_entities:
            # Remove all entities associated with this integration
            await self._async_remove_entities()

        # Remove the config entry
        return await super().async_step_remove(user_input)

    async def _async_remove_entities(self):
        """Remove all entities associated with this integration."""
        _LOGGER.info("Removing all entities associated with eedomus integration")

        # Get all entities from the entity registry
        entity_registry = await self.hass.helpers.entity_registry.async_get_registry()

        # Find all entities that belong to this integration
        entities_to_remove = []
        for entity_entry in entity_registry.entities.values():
            if entity_entry.platform == DOMAIN:
                entities_to_remove.append(entity_entry.entity_id)

        # Remove the entities
        for entity_id in entities_to_remove:
            _LOGGER.info(f"Removing entity: {entity_id}")
            entity_registry.async_remove(entity_id)

        _LOGGER.info(f"Removed {len(entities_to_remove)} entities")

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: config_entries.ConfigEntry):
        """Get the options flow for this handler."""
        return EedomusOptionsFlow(config_entry)
