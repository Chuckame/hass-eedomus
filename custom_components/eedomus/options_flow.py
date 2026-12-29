"""Options flow for eedomus integration with UI/YAML toggle.

Detailed parameter documentation is available in docs/OPTIONS_DOCUMENTATION.md
"""

import datetime
import json
import os

import voluptuous as vol
import yaml
from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers import config_validation as cv

from .const import (
    CONF_API_PROXY_DISABLE_SECURITY,
    CONF_AUTO_CLEANUP,
    CONF_CREATE_AREAS,
    CONF_CUSTOM_DEVICES,
    CONF_ENABLE_API_EEDOMUS,
    CONF_ENABLE_API_PROXY,
    CONF_ENABLE_HISTORY,
    CONF_ENABLE_PANEL,
    CONF_ENABLE_SET_VALUE_RETRY,
    CONF_ENABLE_WEBHOOK,
    CONF_FORCE_BINARY_SENSOR,
    CONF_FORCE_LIGHT,
    CONF_FORCE_SWITCH,
    CONF_HISTORY_PERIPHERALS_PER_SCAN,
    CONF_HTTP_REQUEST_TIMEOUT,
    CONF_IGNORED_PERIPHERALS,
    CONF_INCLUDED_PERIPHERALS,
    CONF_PHP_FALLBACK_ENABLED,
    CONF_PHP_FALLBACK_SCRIPT_NAME,
    CONF_PHP_FALLBACK_TIMEOUT,
    CONF_RELAYS_AS_SWITCH,
    CONF_RENAME_ENTITY_IDS,
    CONF_SCAN_INTERVAL,
    CONF_UNAVAILABLE_AFTER_BATTERY,
    CONF_UNAVAILABLE_AFTER_MAINS,
    CONF_USE_YAML,
    CONF_WEBHOOK_BOX_ONLY,
    CONF_YAML_CONTENT,
    DEFAULT_API_PROXY_DISABLE_SECURITY,
    DEFAULT_AUTO_CLEANUP,
    DEFAULT_CONF_ENABLE_API_EEDOMUS,
    DEFAULT_CONF_ENABLE_API_PROXY,
    DEFAULT_CREATE_AREAS,
    DEFAULT_ENABLE_PANEL,
    DEFAULT_ENABLE_SET_VALUE_RETRY,
    DEFAULT_ENABLE_WEBHOOK,
    DEFAULT_HISTORY_PERIPHERALS_PER_SCAN,
    DEFAULT_HTTP_REQUEST_TIMEOUT,
    DEFAULT_PHP_FALLBACK_ENABLED,
    DEFAULT_PHP_FALLBACK_SCRIPT_NAME,
    DEFAULT_PHP_FALLBACK_TIMEOUT,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_UNAVAILABLE_AFTER,
    DEFAULT_WEBHOOK_BOX_ONLY,
    DEVICE_SCHEMA,
    MIN_SCAN_INTERVAL,
    UI_OPTIONS_SCHEMA,
    YAML_MAPPING_SCHEMA,
)
from .entity import _get_config_value
from .entity_ids import async_rename_entity_ids
from .light_or_switch import LIGHT_OR_SWITCH
from .log import get_logger
from .peripheral_selector import entry_peripherals, peripheral_selector
from .push_webhook import webhook_url
from .sensor_or_binary import choices as binary_sensor_choices

_LOGGER = get_logger(__name__)

# Options managed by the init form, with the value the integration runs
# with when neither entry.options nor entry.data holds the key. The form
# must display what is really in effect, otherwise saving it untouched
# would silently change the behavior.
_OPTION_DEFAULTS = {
    CONF_ENABLE_API_EEDOMUS: DEFAULT_CONF_ENABLE_API_EEDOMUS,
    CONF_ENABLE_API_PROXY: DEFAULT_CONF_ENABLE_API_PROXY,
    CONF_ENABLE_PANEL: DEFAULT_ENABLE_PANEL,
    # The coordinator and async_setup_entry treat a missing history key as
    # disabled; DEFAULT_CONF_ENABLE_HISTORY (True) only pre-fills the
    # config flow form.
    CONF_ENABLE_HISTORY: False,
    CONF_HISTORY_PERIPHERALS_PER_SCAN: DEFAULT_HISTORY_PERIPHERALS_PER_SCAN,
    CONF_SCAN_INTERVAL: DEFAULT_SCAN_INTERVAL,
    CONF_ENABLE_SET_VALUE_RETRY: DEFAULT_ENABLE_SET_VALUE_RETRY,
    CONF_ENABLE_WEBHOOK: DEFAULT_ENABLE_WEBHOOK,
    CONF_WEBHOOK_BOX_ONLY: DEFAULT_WEBHOOK_BOX_ONLY,
    CONF_API_PROXY_DISABLE_SECURITY: DEFAULT_API_PROXY_DISABLE_SECURITY,
    CONF_PHP_FALLBACK_ENABLED: DEFAULT_PHP_FALLBACK_ENABLED,
    CONF_PHP_FALLBACK_SCRIPT_NAME: DEFAULT_PHP_FALLBACK_SCRIPT_NAME,
    CONF_PHP_FALLBACK_TIMEOUT: DEFAULT_PHP_FALLBACK_TIMEOUT,
    CONF_HTTP_REQUEST_TIMEOUT: DEFAULT_HTTP_REQUEST_TIMEOUT,
    CONF_RELAYS_AS_SWITCH: False,
    CONF_FORCE_LIGHT: [],
    CONF_FORCE_SWITCH: [],
    CONF_FORCE_BINARY_SENSOR: [],
    CONF_INCLUDED_PERIPHERALS: [],
    CONF_IGNORED_PERIPHERALS: [],
    CONF_AUTO_CLEANUP: DEFAULT_AUTO_CLEANUP,
    CONF_CREATE_AREAS: DEFAULT_CREATE_AREAS,
    CONF_UNAVAILABLE_AFTER_BATTERY: DEFAULT_UNAVAILABLE_AFTER,
    CONF_UNAVAILABLE_AFTER_MAINS: DEFAULT_UNAVAILABLE_AFTER,
}


async def async_get_translations(hass, language="en"):
    """Load translations for the given language."""
    try:
        # Strip the region subtag (fr-FR, fr-CA, en-GB...) so the base
        # language file is found instead of falling back to English.
        language = str(language).split("-")[0]
        translations_path = os.path.join(
            os.path.dirname(__file__), "translations", f"{language}.json"
        )
        if os.path.exists(translations_path):
            return await hass.async_add_executor_job(
                lambda: json.load(open(translations_path, "r"))
            )
        else:
            _LOGGER.warning(
                f"Translations for language {language} not found. Using English as fallback."
            )
            translations_path = os.path.join(
                os.path.dirname(__file__), "translations", "en.json"
            )
            return await hass.async_add_executor_job(
                lambda: json.load(open(translations_path, "r"))
            )
    except Exception as e:
        _LOGGER.error(f"Failed to load translations: {e}")
        return {}


class EedomusOptionsFlow(config_entries.OptionsFlow):
    """Handle eedomus options with UI/YAML toggle.

    Note: Do NOT override self.hass in subclasses of OptionsFlow.
    The hass property is provided by the parent OptionsFlow class and
    should always be used directly without reinitialization.
    """

    def __init__(self, config_entry):
        """Initialize options flow."""
        super().__init__()
        self._config_entry = config_entry
        self.current_devices = []
        self.use_yaml = False
        self.yaml_content = ""

    def _copy_config_to_options(self):
        """Return the options currently in effect for the config entry.

        Starts from the stored options, so keys unknown to the form are
        preserved, and fills in every form option from options, then
        entry.data (the config flow values), then the integration default.
        """
        entry = self._config_entry
        options = dict(entry.options or {})
        for key, default in _OPTION_DEFAULTS.items():
            options[key] = _get_config_value(entry, key, default)

        _LOGGER.debug(
            "Copied config to options: %s",
            {k: v for k, v in options.items() if k not in ["api_user", "api_secret"]},
        )
        return options

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        """Get the options flow for this handler."""
        return EedomusOptionsFlow(config_entry)

    async def async_step_init(self, user_input=None):
        """Manage the options - comprehensive configuration interface."""
        # Options in effect, needed for both the form defaults and the save
        current = self._copy_config_to_options()

        errors = {}

        # Handle form submission
        if user_input is not None:
            # Overlay the submitted fields on the existing options: keys the
            # form does not manage must survive the save. A selector left
            # empty may not be submitted at all: it means an empty list.
            current = {
                **current,
                CONF_FORCE_LIGHT: [],
                CONF_FORCE_SWITCH: [],
                CONF_FORCE_BINARY_SENSOR: [],
                CONF_INCLUDED_PERIPHERALS: [],
                CONF_IGNORED_PERIPHERALS: [],
                **user_input,
            }
            if set(current[CONF_FORCE_LIGHT]) & set(current[CONF_FORCE_SWITCH]):
                errors["base"] = "light_and_switch"
            elif current[CONF_SCAN_INTERVAL] < MIN_SCAN_INTERVAL:
                errors[CONF_SCAN_INTERVAL] = "invalid_scan_interval"
            else:
                # An action, not an option: it must never be stored.
                if current.pop(CONF_RENAME_ENTITY_IDS, False):
                    try:
                        await async_rename_entity_ids(self.hass, self._config_entry)
                    except Exception:
                        _LOGGER.exception("Failed to rename the entity IDs")
                # Uses async_create_entry as per HA best practices.
                return self.async_create_entry(data=current)

        peripherals = entry_peripherals(self.hass, self._config_entry, LIGHT_OR_SWITCH)
        lights, switches = current[CONF_FORCE_LIGHT], current[CONF_FORCE_SWITCH]
        binary_sensors = current[CONF_FORCE_BINARY_SENSOR]
        included = current[CONF_INCLUDED_PERIPHERALS]
        ignored = current[CONF_IGNORED_PERIPHERALS]
        # All those of the box, even the ignored ones
        box_peripherals = entry_peripherals(self.hass, self._config_entry)

        # Show comprehensive options form
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Optional(
                        CONF_ENABLE_API_EEDOMUS,
                        default=current[CONF_ENABLE_API_EEDOMUS],
                    ): bool,
                    vol.Optional(
                        CONF_ENABLE_API_PROXY, default=current[CONF_ENABLE_API_PROXY]
                    ): bool,
                    vol.Optional(
                        CONF_ENABLE_PANEL, default=current[CONF_ENABLE_PANEL]
                    ): bool,
                    vol.Optional(
                        CONF_HISTORY_PERIPHERALS_PER_SCAN,
                        default=current[CONF_HISTORY_PERIPHERALS_PER_SCAN],
                    ): int,
                    vol.Optional(
                        CONF_SCAN_INTERVAL, default=current[CONF_SCAN_INTERVAL]
                    ): int,
                    vol.Optional(
                        CONF_ENABLE_HISTORY, default=current[CONF_ENABLE_HISTORY]
                    ): bool,
                    vol.Optional(
                        CONF_ENABLE_SET_VALUE_RETRY,
                        default=current[CONF_ENABLE_SET_VALUE_RETRY],
                    ): bool,
                    vol.Optional(
                        CONF_ENABLE_WEBHOOK, default=current[CONF_ENABLE_WEBHOOK]
                    ): bool,
                    vol.Optional(
                        CONF_WEBHOOK_BOX_ONLY, default=current[CONF_WEBHOOK_BOX_ONLY]
                    ): bool,
                    vol.Optional(
                        CONF_API_PROXY_DISABLE_SECURITY,
                        default=current[CONF_API_PROXY_DISABLE_SECURITY],
                    ): bool,
                    vol.Optional(
                        CONF_PHP_FALLBACK_ENABLED,
                        default=current[CONF_PHP_FALLBACK_ENABLED],
                    ): bool,
                    vol.Optional(
                        CONF_PHP_FALLBACK_SCRIPT_NAME,
                        default=current[CONF_PHP_FALLBACK_SCRIPT_NAME],
                    ): str,
                    vol.Optional(
                        CONF_PHP_FALLBACK_TIMEOUT,
                        default=current[CONF_PHP_FALLBACK_TIMEOUT],
                    ): int,
                    vol.Optional(
                        CONF_HTTP_REQUEST_TIMEOUT,
                        default=current[CONF_HTTP_REQUEST_TIMEOUT],
                    ): int,
                    vol.Optional(
                        CONF_RELAYS_AS_SWITCH, default=current[CONF_RELAYS_AS_SWITCH]
                    ): bool,
                    # As a default, they would come back once cleared
                    vol.Optional(
                        CONF_FORCE_LIGHT, description={"suggested_value": lights}
                    ): peripheral_selector(peripherals, lights),
                    vol.Optional(
                        CONF_FORCE_SWITCH, description={"suggested_value": switches}
                    ): peripheral_selector(peripherals, switches),
                    vol.Optional(
                        CONF_FORCE_BINARY_SENSOR,
                        description={"suggested_value": binary_sensors},
                    ): peripheral_selector(
                        binary_sensor_choices(
                            entry_peripherals(
                                self.hass,
                                self._config_entry,
                                ("sensor", "binary_sensor"),
                            )
                        ),
                        binary_sensors,
                    ),
                    vol.Optional(
                        CONF_INCLUDED_PERIPHERALS,
                        description={"suggested_value": included},
                    ): peripheral_selector(box_peripherals, included),
                    vol.Optional(
                        CONF_IGNORED_PERIPHERALS,
                        description={"suggested_value": ignored},
                    ): peripheral_selector(box_peripherals, ignored),
                    vol.Optional(
                        CONF_AUTO_CLEANUP, default=current[CONF_AUTO_CLEANUP]
                    ): bool,
                    vol.Optional(
                        CONF_CREATE_AREAS, default=current[CONF_CREATE_AREAS]
                    ): bool,
                    vol.Optional(
                        CONF_UNAVAILABLE_AFTER_BATTERY,
                        default=current[CONF_UNAVAILABLE_AFTER_BATTERY],
                    ): vol.All(int, vol.Range(min=0)),
                    vol.Optional(
                        CONF_UNAVAILABLE_AFTER_MAINS,
                        default=current[CONF_UNAVAILABLE_AFTER_MAINS],
                    ): vol.All(int, vol.Range(min=0)),
                    vol.Optional(
                        CONF_RENAME_ENTITY_IDS,
                        default=current.get(CONF_RENAME_ENTITY_IDS, False),
                    ): bool,
                }
            ),
            description_placeholders={
                "webhook_url": webhook_url(self.hass, self._config_entry)
            },
            errors=errors,
        )

    async def _async_yaml_editor_placeholders(
        self, preview_content, status_key=None, error=""
    ):
        """Build the description placeholders of the yaml_editor step.

        The description text itself ships as the options.step.yaml_editor
        translation (strings.json + translations/): only dynamic values are
        injected here. The preview status text comes from the same step's
        status_valid/status_invalid translation keys, so it renders in the
        user's language instead of hardcoded English.
        """
        language = self.hass.config.language if self.hass else "en"
        translations = (
            await async_get_translations(self.hass, language) if self.hass else {}
        )
        yaml_editor = ((translations.get("options") or {}).get("step") or {}).get(
            "yaml_editor", {}
        )
        if status_key:
            preview_status = yaml_editor.get(status_key, "").format(error=error)
        else:
            preview_status = ""
        return {
            # The {description} slot of the options.step.yaml_editor
            # template carries the dedicated editor intro
            # (options.step.yaml_editor.editor_intro), NOT the top-level
            # integration description rendered by the first form. A tree
            # mapping the key to JSON null falls through the or-chain
            # instead of rendering null.
            "description": yaml_editor.get("editor_intro")
            or yaml_editor.get("description_fallback")
            or "Edit YAML configuration",
            "helper": yaml_editor.get(
                "helper",
                "Modify the YAML below. Click 'Preview' to validate before saving.",
            ),
            "preview_content": preview_content,
            "preview_status": preview_status,
        }

    async def async_step_yaml_editor(self, user_input=None):
        """Handle YAML configuration editing with rich editor interface."""
        errors = {}
        invalid_yaml_error = ""

        # Check if user wants to preview YAML
        if user_input is not None and user_input.get("action") == "preview":
            yaml_content = user_input.get("yaml_content", "")
            try:
                # Parse and validate
                parsed_yaml = yaml.safe_load(yaml_content) or {}
                from .const import YAML_MAPPING_SCHEMA

                YAML_MAPPING_SCHEMA(parsed_yaml)

                # Return preview
                placeholders = await self._async_yaml_editor_placeholders(
                    f"```yaml\n{yaml_content}\n```", "status_valid"
                )
                return self.async_show_form(
                    step_id="yaml_editor",
                    data_schema=vol.Schema(
                        {
                            vol.Optional("yaml_content", default=yaml_content): str,
                            vol.Optional("preview_mode"): bool,
                        }
                    ),
                    description_placeholders=placeholders,
                    errors=errors,
                )
            except (yaml.YAMLError, vol.Invalid) as e:
                # Translated error key: options.error.invalid_yaml, with the
                # raw exception injected as the {error} placeholder. The
                # preview status comes from the step's status_invalid key.
                errors["base"] = "invalid_yaml"
                placeholders = await self._async_yaml_editor_placeholders(
                    f"```yaml\n{yaml_content}\n```", "status_invalid", error=str(e)
                )
                placeholders["error"] = str(e)
                return self.async_show_form(
                    step_id="yaml_editor",
                    data_schema=vol.Schema(
                        {
                            vol.Optional("yaml_content", default=yaml_content): str,
                        }
                    ),
                    description_placeholders=placeholders,
                    errors=errors,
                )

        # Save YAML configuration
        if user_input is not None and user_input.get("yaml_content"):
            yaml_content = user_input.get("yaml_content", "")

            try:
                # Parse and validate
                parsed_yaml = yaml.safe_load(yaml_content) or {}
                from .const import YAML_MAPPING_SCHEMA

                validated = YAML_MAPPING_SCHEMA(parsed_yaml)

                # Save to custom_mapping.yaml
                custom_mapping_path = os.path.join(
                    os.path.dirname(__file__), "config", "custom_mapping.yaml"
                )

                # Use async_add_executor_job to avoid blocking calls
                await self.hass.async_add_executor_job(
                    lambda: open(custom_mapping_path, "w").write(yaml_content)
                )

                _LOGGER.info("YAML configuration saved successfully")

                # Overlay the YAML keys on the existing options
                options = {
                    **self._copy_config_to_options(),
                    CONF_USE_YAML: True,
                    "yaml_content": yaml_content,
                }

                # Save options to config entry - using data parameter as per HA best practices
                _LOGGER.debug("Saving YAML configuration")
                return self.async_create_entry(data=options)
            except (yaml.YAMLError, vol.Invalid) as e:
                # Translated error key (options.error.invalid_yaml); the raw
                # exception is injected as the {error} placeholder of the
                # re-displayed form below.
                errors["base"] = "invalid_yaml"
                invalid_yaml_error = str(e)
                _LOGGER.error(f"Failed to save YAML configuration: {e}")

        # Load current YAML configuration
        try:
            custom_mapping_path = os.path.join(
                os.path.dirname(__file__), "config", "custom_mapping.yaml"
            )

            # Use async_add_executor_job to avoid blocking calls
            if os.path.exists(custom_mapping_path):
                yaml_content = await self.hass.async_add_executor_job(
                    lambda: open(custom_mapping_path, "r").read()
                )
            else:
                # Provide template
                yaml_content = """# Eedomus Custom Mapping Configuration
# Edit this file to override default device mappings

metadata:
  version: \"1.0\"
  last_modified: \""" + str(datetime.datetime.now().strftime('%Y-%m-%d')) + "\"
  changes: []

custom_rules: []
custom_usage_id_mappings: {}
temperature_setpoint_mappings: {}
custom_name_patterns: []

custom_devices:
  # Example:
  # - eedomus_id: \"12345\"
  #   ha_entity: \"light.my_light\"
  #   type: \"light\"
  #   ha_subtype: \"rgbw\"
  #   icon: \"mdi:lightbulb\"
  #   room: \"Living Room\"
"""
        except Exception as e:
            _LOGGER.error(f"Failed to load YAML configuration: {e}")
            yaml_content = """# Eedomus Custom Mapping Configuration
# Add your custom device mappings here
"""

        # The description markdown (options.step.yaml_editor translation)
        # renders the preview of the current configuration; the placeholders
        # come from the flat loader exactly as before.
        placeholders = await self._async_yaml_editor_placeholders(
            f"```yaml\n{yaml_content}\n```"
        )
        if invalid_yaml_error:
            placeholders["error"] = invalid_yaml_error

        return self.async_show_form(
            step_id="yaml_editor",
            data_schema=vol.Schema(
                {
                    vol.Optional("yaml_content", default=yaml_content): str,
                }
            ),
            description_placeholders=placeholders,
            errors=errors,
        )

    # async_step_ui method removed - using YAML editor only


# Utility functions to load/save the mappings
async def async_load_mapping(hass, config_dir):
    """Load custom mapping from file."""
    mapping_path = os.path.join(
        os.path.dirname(__file__), "config", "custom_mapping.yaml"
    )
    if os.path.exists(mapping_path):
        try:
            with open(mapping_path, "r") as f:
                return yaml.safe_load(f) or {}
        except Exception as e:
            _LOGGER.error(f"Failed to load mapping: {e}")
    return {}


async def async_save_custom_mapping(hass, config_dir, mapping):
    """Save custom mapping to file."""
    mapping_path = os.path.join(
        os.path.dirname(__file__), "config", "custom_mapping.yaml"
    )
    try:
        with open(mapping_path, "w") as f:
            yaml.dump(mapping, f, default_flow_style=False, sort_keys=False)
        return True
    except Exception as e:
        _LOGGER.error(f"Failed to save mapping: {e}")
        return False
