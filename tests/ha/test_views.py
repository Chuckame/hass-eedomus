"""Access to the HTTP views called by the box, in a real Home Assistant."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from http import HTTPStatus
from typing import Any

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_mock_service,
)
from pytest_homeassistant_custom_component.test_util import mock_real_ip
from pytest_homeassistant_custom_component.typing import ClientSessionGenerator

from custom_components.eedomus.const import DOMAIN

from .fake_box import BOX_HOST, RELAY_ID, FakeEedomusBox

OTHER_HOST = "192.0.2.20"
UNKNOWN_HOST = "192.0.2.99"
WEBHOOK = "/api/eedomus/webhook"
PROXY = "/api/eedomus/apiproxy/services/test/do"

Post = Callable[..., Awaitable[HTTPStatus]]


@pytest.fixture
def post(hass: HomeAssistant, hass_client_no_auth: ClientSessionGenerator) -> Post:
    """Return a function posting to Home Assistant from a given address.

    The test client freezes the routes: the entries have to be set up before
    the first call.
    """
    set_ip = mock_real_ip(hass.http.app)
    client = None

    async def _post(url: str, remote: str, body: Any = None) -> HTTPStatus:
        nonlocal client
        client = client or await hass_client_no_auth()
        set_ip(remote)
        response = await client.post(url, json=body or {"action": "partial_refresh"})
        await hass.async_block_till_done()
        return HTTPStatus(response.status)

    return _post


async def _add_push_entry(
    hass: HomeAssistant, host: str, **data: Any
) -> MockConfigEntry:
    """Set up a push-only entry."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=f"eedomus_{host}",
        version=5,
        data={
            "api_host": host,
            "api_eedomus": False,
            "enable_api_proxy": True,
            "enable_panel": False,
            **data,
        },
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_views_follow_the_new_host(
    hass: HomeAssistant,
    post: Post,
    box: FakeEedomusBox,
    init_integration: MockConfigEntry,
) -> None:
    """After an address change, the new one is accepted and the old one refused."""
    assert await post(WEBHOOK, BOX_HOST) is HTTPStatus.OK
    assert await post(WEBHOOK, OTHER_HOST) is HTTPStatus.FORBIDDEN

    box.host = OTHER_HOST
    hass.config_entries.async_update_entry(
        init_integration, data={**init_integration.data, "api_host": OTHER_HOST}
    )
    await hass.async_block_till_done()
    assert init_integration.state is ConfigEntryState.LOADED

    assert await post(WEBHOOK, OTHER_HOST) is HTTPStatus.OK
    assert await post(WEBHOOK, BOX_HOST) is HTTPStatus.FORBIDDEN


@pytest.mark.parametrize("action", ["refresh", "partial_refresh"])
async def test_refresh_updates_the_entities(
    hass: HomeAssistant,
    post: Post,
    box: FakeEedomusBox,
    init_integration: MockConfigEntry,
    action: str,
) -> None:
    """The entities show the values that the box asked to read."""
    box.update(RELAY_ID, last_value="100")
    assert await post(WEBHOOK, BOX_HOST, {"action": action}) is HTTPStatus.OK
    assert hass.states.get(f"light.eedomus_{RELAY_ID}").state == "on"


async def test_unloaded_entry_is_refused(
    hass: HomeAssistant, post: Post, init_integration: MockConfigEntry
) -> None:
    """Nothing is accepted on behalf of an unloaded entry."""
    assert await post(WEBHOOK, BOX_HOST) is HTTPStatus.OK
    await hass.config_entries.async_unload(init_integration.entry_id)
    assert await post(WEBHOOK, BOX_HOST) is HTTPStatus.FORBIDDEN


async def test_disabled_feature_is_refused(
    hass: HomeAssistant, post: Post, init_integration: MockConfigEntry
) -> None:
    """A view registered for an entry does not serve one that disables it."""
    async_mock_service(hass, "test", "do")
    # The proxy is disabled at BOX_HOST, the webhook at OTHER_HOST
    await _add_push_entry(hass, OTHER_HOST, enable_webhook=False)

    assert await post(WEBHOOK, BOX_HOST) is HTTPStatus.OK
    assert await post(WEBHOOK, OTHER_HOST) is HTTPStatus.FORBIDDEN
    assert await post(PROXY, BOX_HOST) is HTTPStatus.FORBIDDEN
    assert await post(PROXY, OTHER_HOST) is HTTPStatus.OK


async def test_every_box_is_accepted(hass: HomeAssistant, post: Post) -> None:
    """Two boxes can call the same view; an unknown address cannot."""
    calls = async_mock_service(hass, "test", "do")
    await _add_push_entry(hass, BOX_HOST)
    await _add_push_entry(hass, OTHER_HOST)

    assert await post(PROXY, BOX_HOST, {"box": 1}) is HTTPStatus.OK
    assert await post(PROXY, OTHER_HOST, {"box": 2}) is HTTPStatus.OK
    assert await post(PROXY, UNKNOWN_HOST, {"box": 3}) is HTTPStatus.FORBIDDEN
    assert [call.data for call in calls] == [{"box": 1}, {"box": 2}]


async def test_disabled_security(hass: HomeAssistant, post: Post) -> None:
    """The debug option accepts any address, only where it is enabled."""
    async_mock_service(hass, "test", "do")
    await _add_push_entry(hass, BOX_HOST)
    debug = await _add_push_entry(
        hass, OTHER_HOST, api_proxy_disable_security=True, enable_webhook=False
    )

    assert await post(PROXY, UNKNOWN_HOST) is HTTPStatus.OK
    assert await post(WEBHOOK, UNKNOWN_HOST) is HTTPStatus.FORBIDDEN

    await hass.config_entries.async_unload(debug.entry_id)
    assert await post(PROXY, UNKNOWN_HOST) is HTTPStatus.FORBIDDEN
