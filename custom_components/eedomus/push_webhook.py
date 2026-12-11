"""Home Assistant webhook the box calls when a peripheral changes.

Unlike the view of webhook.py, its URL is a secret of its own: one per config
entry, generated once and kept in its data.
"""

from __future__ import annotations

import json
import re
from typing import Any, Optional

from aiohttp import web
from homeassistant.components import webhook
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.network import NoURLAvailableError

from .const import (
    CONF_API_HOST,
    CONF_ENABLE_API_EEDOMUS,
    CONF_ENABLE_WEBHOOK,
    CONF_WEBHOOK_BOX_ONLY,
    CONF_WEBHOOK_ID,
    DEFAULT_CONF_ENABLE_API_EEDOMUS,
    DEFAULT_ENABLE_WEBHOOK,
    DEFAULT_WEBHOOK_BOX_ONLY,
    DOMAIN,
)
from .entity import _get_config_value
from .http_access import BoxAddress
from .log import box_log_context, get_logger, resolve_box_tag

_LOGGER = get_logger(__name__)

_FORM_TYPES = ("application/x-www-form-urlencoded", "multipart/form-data")
_PERIPH_ID = re.compile(r"[0-9]{1,12}")
_MAX_VALUE_LENGTH = 255


def is_enabled(entry: ConfigEntry) -> bool:
    """Whether the entry has a webhook: pull mode, and the webhook option."""
    return bool(
        _get_config_value(
            entry, CONF_ENABLE_API_EEDOMUS, DEFAULT_CONF_ENABLE_API_EEDOMUS
        )
        and _get_config_value(entry, CONF_ENABLE_WEBHOOK, DEFAULT_ENABLE_WEBHOOK)
    )


@callback
def async_ensure_id(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Give a webhook id to an entry that has none yet.

    Only before the update listener is added: it would reload the entry.
    """
    if not entry.data.get(CONF_WEBHOOK_ID):
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_WEBHOOK_ID: webhook.async_generate_id()}
        )


def webhook_url(hass: HomeAssistant, entry: ConfigEntry) -> str:
    """Return the URL to show to the user, "-" when there is none."""
    webhook_id = entry.data.get(CONF_WEBHOOK_ID)
    if not webhook_id or not is_enabled(entry):
        return "-"
    try:
        # The webhook only accepts local calls
        return webhook.async_generate_url(hass, webhook_id, allow_external=False)
    except NoURLAvailableError:
        return webhook.async_generate_path(webhook_id)


@callback
def async_register(hass: HomeAssistant, entry: ConfigEntry, coordinator) -> None:
    """Register the webhook of an entry, until it is unloaded."""
    webhook_id = entry.data[CONF_WEBHOOK_ID]
    webhook.async_register(
        hass,
        DOMAIN,
        "Eedomus",
        webhook_id,
        PushHandler(hass, entry, coordinator).async_handle,
        local_only=True,
        allowed_methods=("GET", "POST"),
    )
    entry.async_on_unload(lambda: webhook.async_unregister(hass, webhook_id))


class PushHandler:
    """Handle the calls to the webhook of an entry."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, coordinator) -> None:
        """Initialize the handler."""
        self._entry = entry
        self._coordinator = coordinator
        self._box = BoxAddress(hass, _get_config_value(entry, CONF_API_HOST, ""))
        # Addresses already reported in the log
        self._refused: set[str] = set()

    async def async_handle(self, hass, webhook_id, request) -> web.Response:
        """Handle a call; never raises, as Home Assistant would log the id."""
        with box_log_context(resolve_box_tag(self._entry)):
            try:
                return await self._async_handle(request)
            except Exception:
                _LOGGER.exception("Failed to handle a webhook call")
                return web.Response(status=500)

    async def _async_handle(self, request) -> web.Response:
        """Apply the value pushed by the box, or have it read."""
        if _get_config_value(
            self._entry, CONF_WEBHOOK_BOX_ONLY, DEFAULT_WEBHOOK_BOX_ONLY
        ) and not await self._box.async_matches(request.remote):
            if request.remote not in self._refused:
                self._refused.add(request.remote)
                _LOGGER.warning(
                    "Webhook call refused: %s is not the address of the box",
                    request.remote,
                )
            return web.Response(status=403)

        try:
            periph_id, value = parse_params(await _async_params(request))
        except Exception as err:
            _LOGGER.debug("Invalid webhook call: %s", err)
            return web.Response(status=400, text="Invalid parameters")

        coordinator = self._coordinator
        if periph_id in coordinator.ignored_peripherals:
            pass
        elif periph_id not in (coordinator.data or {}):
            _LOGGER.debug("Webhook call for an unknown peripheral: %s", periph_id)
        elif value is None or not coordinator.async_push_value(periph_id, value):
            coordinator.async_request_read(periph_id)
        return web.Response(text="OK")


async def _async_params(request) -> dict[str, Any]:
    """Return the parameters of a call: query string, form or JSON object."""
    params: dict[str, Any] = dict(request.query)
    if request.method == "POST":
        content_type = request.headers.get("Content-Type", "").split(";")[0]
        if content_type.strip().lower() in _FORM_TYPES:
            params.update(await request.post())
        elif body := (await request.text()).strip():
            data = json.loads(body)
            if not isinstance(data, dict):
                raise ValueError("the body is not a JSON object")
            params.update(data)
    return params


def parse_params(params: dict[str, Any]) -> tuple[str, Optional[str]]:
    """Return the peripheral id and the value, None when it is not given."""
    periph_id = _text(params.get("periph_id"))
    if periph_id is None or not _PERIPH_ID.fullmatch(periph_id):
        raise ValueError("invalid periph_id")
    value = _text(params.get("value"))
    if value is not None and len(value) > _MAX_VALUE_LENGTH:
        raise ValueError("value too long")
    return periph_id, value


def _text(param: Any) -> Optional[str]:
    """Return a parameter as a string, None when it is missing or empty."""
    if param is None:
        return None
    if isinstance(param, bool) or not isinstance(param, (str, int, float)):
        raise ValueError("neither a string nor a number")
    return str(param).strip() or None
