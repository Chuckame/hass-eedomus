import json

from aiohttp import web
from homeassistant.components.http import HomeAssistantView

from .const import CONF_ENABLE_API_PROXY, DEFAULT_CONF_ENABLE_API_PROXY
from .http_access import find_calling_entry, is_security_disabled
from .log import get_logger

_LOGGER = get_logger(__name__)


class EedomusApiProxyView(HomeAssistantView):
    requires_auth = False
    url = "/api/eedomus/apiproxy/{path:.+}"
    name = "api:eedomus:apiproxy"

    async def post(self, request, path: str):  # Add the path parameter here
        client_ip = request.remote
        hass = request.app["hass"]
        _LOGGER.debug(f"Request from {client_ip}")

        config_entry = find_calling_entry(
            hass, client_ip, CONF_ENABLE_API_PROXY, DEFAULT_CONF_ENABLE_API_PROXY
        )
        if config_entry is None:
            _LOGGER.warning(f"Unauthorized IP: {client_ip}")
            return web.Response(text="Unauthorized", status=403)

        # Log warning if security is disabled
        if is_security_disabled(config_entry):
            _LOGGER.warning(
                f"SECURITY WARNING: IP validation disabled for debugging. Request from {client_ip}"
            )

        try:
            # 1. Parse JSON
            data = await request.json()

            # 2. Extract domain and service from path (e.g., "services/light/turn_on")
            parts = path.split("/")
            if len(parts) < 3 or parts[0] != "services":
                return web.Response(text="Invalid path", status=400)

            domain = parts[1]
            service = parts[2]

            # 3. Call the Home Assistant service
            await hass.services.async_call(domain, service, data)

            _LOGGER.info(f"Service {domain}.{service} called with data: {data}")

            return web.Response(text="OK")

        except json.JSONDecodeError:
            return web.Response(text="Invalid JSON", status=400)
        except Exception as e:
            _LOGGER.error("Webhook error: %s", str(e), exc_info=True)
            return web.Response(text="Internal error", status=500)
