"""Access control of the HTTP views called by the eedomus boxes."""

from __future__ import annotations

from typing import Optional

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant

from .const import (
    CONF_API_HOST,
    CONF_API_PROXY_DISABLE_SECURITY,
    DEFAULT_API_PROXY_DISABLE_SECURITY,
    DOMAIN,
)
from .entity import _get_config_value


def is_security_disabled(entry: ConfigEntry) -> bool:
    """Whether the IP check is disabled for a config entry (debug only)."""
    return bool(
        _get_config_value(
            entry, CONF_API_PROXY_DISABLE_SECURITY, DEFAULT_API_PROXY_DISABLE_SECURITY
        )
    )


def find_calling_entry(
    hass: HomeAssistant, remote: Optional[str], feature: str, default: bool
) -> Optional[ConfigEntry]:
    """Return the config entry allowed to serve a request, None to refuse it.

    Home Assistant cannot replace nor remove a registered view, so nothing is
    captured at setup: the loaded entries, their current box address and
    whether they enable the feature (an option name and its default) are
    looked up on every request.
    """
    entries = [
        entry
        for entry in hass.config_entries.async_entries(DOMAIN)
        if entry.state is ConfigEntryState.LOADED
        and _get_config_value(entry, feature, default)
    ]
    for entry in entries:
        if remote and _get_config_value(entry, CONF_API_HOST) == remote:
            return entry
    for entry in entries:
        if is_security_disabled(entry):
            return entry
    return None
