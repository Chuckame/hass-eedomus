import json

from aiohttp import web
from homeassistant.components.http import HomeAssistantView

from .const import (
    CONF_ENABLE_WEBHOOK,
    COORDINATOR,
    DEFAULT_ENABLE_WEBHOOK,
    DOMAIN,
)
from .http_access import find_calling_entry, is_security_disabled
from .log import box_log_context, get_logger, resolve_box_tag

_LOGGER = get_logger(__name__)


## webhook
class EedomusWebhookView(HomeAssistantView):
    requires_auth = False
    url = "/api/eedomus/webhook"
    name = "api:eedomus:webhook"

    async def post(self, request):
        client_ip = request.remote
        hass = request.app["hass"]

        config_entry = find_calling_entry(
            hass, client_ip, CONF_ENABLE_WEBHOOK, DEFAULT_ENABLE_WEBHOOK
        )
        if config_entry is None:
            _LOGGER.warning(f"Unauthorized IP: {client_ip}")
            return web.Response(text="Unauthorized", status=403)

        # Ticket 113: the whole handling runs inside a box log context -
        # every line carries the box's tag.
        with box_log_context(resolve_box_tag(config_entry)):
            _LOGGER.debug(f"Request from {client_ip}")

            # Log warning if security is disabled
            if is_security_disabled(config_entry):
                _LOGGER.warning(
                    f"SECURITY WARNING: IP validation disabled for debugging. "
                    f"Request from {client_ip}"
                )

            try:
                # 1. Parse JSON first (fail fast if invalid)
                data = await request.json()
                # A non-dict body (list, string...) has no action key:
                # reject it as unrecognized instead of crashing on
                # data.get and answering 500.
                if not isinstance(data, dict) or (
                    data.get("action") != "refresh"
                    and data.get("action") != "partial_refresh"
                    and data.get("action") != "reload"
                ):
                    return web.Response(text="Unrecognized action", status=400)

                # 2. Get coordinator safely
                domain_data = hass.data.get(DOMAIN, {})
                entry_data = domain_data.get(config_entry.entry_id, {})
                coordinator = entry_data.get(COORDINATOR)

                if coordinator is None:
                    _LOGGER.error(
                        "Coordinator not found for entry_id: %s",
                        config_entry.entry_id,
                    )
                    return web.Response(text="Coordinator not available", status=500)

                # 3. Execute refresh or reload
                _LOGGER.info("Triggering eedomus %s", data.get("action"))
                if data.get("action") == "refresh":
                    await coordinator._async_full_refresh()
                if data.get("action") == "partial_refresh":
                    await coordinator._async_partial_refresh()
                # These methods only update the data: tell the entities
                coordinator.async_update_listeners()
                if data.get("action") == "reload":
                    _LOGGER.info("Reloading eedomus integration")
                    await hass.config_entries.async_reload(config_entry.entry_id)
                    _LOGGER.info("Eedomus integration reloaded successfully")
                return web.Response(text="OK")

            except json.JSONDecodeError:
                return web.Response(text="Invalid JSON", status=400)
            except Exception as e:
                _LOGGER.error("Webhook error: %s", str(e), exc_info=True)
                return web.Response(text="Internal error", status=500)
