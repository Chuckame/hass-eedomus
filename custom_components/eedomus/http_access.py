"""Access control of the HTTP views called by the eedomus boxes."""

from __future__ import annotations

import asyncio
import time
from ipaddress import IPv4Address, IPv6Address, ip_address
from typing import Optional, Union
from urllib.parse import urlsplit

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant

from .const import (
    CONF_API_HOST,
    CONF_API_PROXY_DISABLE_SECURITY,
    DEFAULT_API_PROXY_DISABLE_SECURITY,
    DOMAIN,
)
from .entity import _get_config_value
from .log import get_logger

_LOGGER = get_logger(__name__)


# Seconds between two resolutions of the name of a box
RESOLVE_INTERVAL = 60


def _parse_ip(address: Optional[str]) -> Union[IPv4Address, IPv6Address, None]:
    """Return an IP address, None if it is something else (a host name...)."""
    try:
        ip = ip_address(address or "")
    except ValueError:
        return None
    # An IPv4 client seen through an IPv6 socket
    return getattr(ip, "ipv4_mapped", None) or ip


class BoxAddress:
    """The address of a box, as configured: an IP address or a host name."""

    def __init__(self, hass: HomeAssistant, host: str) -> None:
        """Initialize from api_host, which may hold a port."""
        self._hass = hass
        host = host.strip()
        if _parse_ip(host) is None:
            try:
                host = urlsplit(f"//{host}").hostname or ""
            except ValueError:
                host = ""
        self._host = host
        ip = _parse_ip(host)
        self._is_name = ip is None
        self._ips = {ip} - {None}
        self._resolved_at: Optional[float] = None
        self._lock = asyncio.Lock()

    async def async_matches(self, remote: Optional[str]) -> bool:
        """Whether a request comes from the box.

        A name is only resolved when the address is not the last known one,
        and not at each call; a name that cannot be resolved matches nothing.
        """
        ip = _parse_ip(remote)
        if ip is None:
            return False
        if ip not in self._ips and self._is_name:
            # The calls received meanwhile wait for the result
            async with self._lock:
                await self._async_resolve()
        return ip in self._ips

    async def _async_resolve(self) -> None:
        """Resolve the name of the box."""
        now = time.monotonic()
        if self._resolved_at is not None and now - self._resolved_at < RESOLVE_INTERVAL:
            return
        self._resolved_at = now
        try:
            # In the executor
            infos = await self._hass.loop.getaddrinfo(self._host, None)
        except (OSError, UnicodeError) as err:
            _LOGGER.debug("Cannot resolve the name of the box: %s", err)
            return
        self._ips = {_parse_ip(info[4][0]) for info in infos} - {None}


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
