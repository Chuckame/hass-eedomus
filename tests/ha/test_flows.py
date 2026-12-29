"""Config flow and options flow in a real Home Assistant."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.eedomus.const import DOMAIN

from .fake_box import FakeEedomusBox
from .flow_helpers import submit_rooms

# What the integration runs with when a key is neither in options nor in data
RUNTIME_DEFAULTS = {
    "api_eedomus": True,
    "enable_api_proxy": False,
    "enable_panel": True,
    "history": False,
    "history_peripherals_per_scan": 1,
    "scan_interval": 300,
    "enable_set_value_retry": True,
    "enable_webhook": True,
    "webhook_box_only": True,
    "api_proxy_disable_security": False,
    "php_fallback_enabled": False,
    "php_fallback_script_name": "fallback.php",
    "php_fallback_timeout": 5,
    "http_request_timeout": 10,
    "relays_as_switch": False,
    "force_light": [],
    "force_switch": [],
    "force_binary_sensor": [],
    "included_peripherals": [],
    "ignored_peripherals": [],
    "auto_cleanup": True,
    "create_areas": True,
    "unavailable_after_battery": 0,
    "unavailable_after_mains": 0,
}
# Multiple selectors have no default: it would come back once cleared
SELECTORS = {
    "force_light",
    "force_switch",
    "force_binary_sensor",
    "included_peripherals",
    "ignored_peripherals",
}
# The form also has an action: always unticked, never stored
FORM_DEFAULTS = {k: v for k, v in RUNTIME_DEFAULTS.items() if k not in SELECTORS} | {
    "rename_entity_ids": False
}
# Values a user may have picked in the config flow: all non-default
CONFIG_FLOW_VALUES = {
    "enable_api_proxy": True,
    "enable_panel": False,
    "scan_interval": 120,
    "enable_set_value_retry": False,
    "enable_webhook": False,
    "api_proxy_disable_security": True,
    "php_fallback_enabled": True,
    "php_fallback_script_name": "custom.php",
    "php_fallback_timeout": 8,
    "http_request_timeout": 45,
    "auto_cleanup": False,
    "create_areas": False,
}


async def _open_options(hass: HomeAssistant, entry: MockConfigEntry) -> dict[str, Any]:
    """Open the options form."""
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "init"
    return result


async def _save_options(
    hass: HomeAssistant, entry: MockConfigEntry, user_input: dict[str, Any]
) -> None:
    """Open the options form and submit it."""
    form = await _open_options(hass, entry)
    result = await hass.config_entries.options.async_configure(
        form["flow_id"], user_input
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()


async def test_config_flow_creates_the_entry(
    hass: HomeAssistant, box: FakeEedomusBox
) -> None:
    """The user step checks the box and creates a working entry."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "api_host": box.host,
            "api_user": box.api_user,
            "api_secret": box.api_secret,
            "api_eedomus": True,
            "enable_api_proxy": False,
            "history": False,
            "min_request_delay": 0.1,
        },
    )
    await hass.async_block_till_done()
    assert result["step_id"] == "rooms"
    result = await submit_rooms(hass, result)

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].state is ConfigEntryState.LOADED


async def test_config_flow_refuses_bad_credentials(
    hass: HomeAssistant, box: FakeEedomusBox
) -> None:
    """Credentials refused by the box show the connection error."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "api_host": box.host,
            "api_user": box.api_user,
            "api_secret": "wrong",
            "api_eedomus": True,
            "enable_api_proxy": False,
        },
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}


class TestOptionsDefaults:
    """The form shows the values in effect: options > data > default."""

    @pytest.fixture
    def entry_data(self, entry_data: dict[str, Any]) -> dict[str, Any]:
        """Keep only the connection: no option chosen in the config flow."""
        return {k: entry_data[k] for k in ("api_host", "api_user", "api_secret")}

    async def test_runtime_defaults(
        self, hass: HomeAssistant, config_entry: MockConfigEntry
    ) -> None:
        """Without any stored value, the form shows the runtime defaults."""
        form = await _open_options(hass, config_entry)
        assert form["data_schema"]({}) == FORM_DEFAULTS

    async def test_config_flow_values(
        self, hass: HomeAssistant, config_entry: MockConfigEntry
    ) -> None:
        """The values chosen in the config flow are the form defaults."""
        hass.config_entries.async_update_entry(
            config_entry, data={**config_entry.data, **CONFIG_FLOW_VALUES}
        )
        form = await _open_options(hass, config_entry)
        assert form["data_schema"]({}) == FORM_DEFAULTS | CONFIG_FLOW_VALUES

    async def test_options_win_over_data(
        self, hass: HomeAssistant, config_entry: MockConfigEntry
    ) -> None:
        """A stored option wins over the config flow value, even when falsy."""
        hass.config_entries.async_update_entry(
            config_entry,
            data={**config_entry.data, "scan_interval": 120, "enable_webhook": True},
            options={"scan_interval": 60, "enable_webhook": False},
        )
        defaults = (await _open_options(hass, config_entry))["data_schema"]({})
        assert defaults["scan_interval"] == 60
        assert defaults["enable_webhook"] is False


class TestOptionsSave:
    """Saving the form only changes what was submitted."""

    @pytest.fixture
    def entry_data(self, entry_data: dict[str, Any]) -> dict[str, Any]:
        """Return an entry with values chosen in the config flow."""
        return entry_data | {"scan_interval": 120, "http_request_timeout": 45}

    @pytest.fixture
    def entry_options(self) -> dict[str, Any]:
        """Return options the form knows nothing about."""
        return {"history_retry_delay_hours": 6, "unknown_option": ["kept"]}

    async def test_untouched_form_changes_nothing(
        self, hass: HomeAssistant, init_integration: MockConfigEntry
    ) -> None:
        """Saving without touching anything keeps every value in effect."""
        await _save_options(hass, init_integration, {})

        assert init_integration.options == RUNTIME_DEFAULTS | {
            "enable_panel": False,
            "scan_interval": 120,
            "http_request_timeout": 45,
            "history_retry_delay_hours": 6,
            "unknown_option": ["kept"],
        }
        # The save reloads the entry
        assert init_integration.state is ConfigEntryState.LOADED

    async def test_submitted_value_is_saved(
        self, hass: HomeAssistant, init_integration: MockConfigEntry
    ) -> None:
        """A submitted field is saved, unknown options survive."""
        await _save_options(hass, init_integration, {"scan_interval": 90})

        assert init_integration.options["scan_interval"] == 90
        assert init_integration.options["http_request_timeout"] == 45
        assert init_integration.options["unknown_option"] == ["kept"]
