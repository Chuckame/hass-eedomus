"""Fixtures of the real Home Assistant suite.

Run it on its own, with the dependencies of requirements-test-ha.txt:

    python -m pytest tests/ha/ -q

Main fixtures: `box` (the fictitious eedomus box, see fake_box.py),
`config_entry` (not set up yet) and `init_integration` (set up and loaded,
unloaded at the end of the test).
"""

from __future__ import annotations

from collections.abc import AsyncGenerator, Awaitable, Callable, Generator
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.loader import async_get_integration
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.eedomus.const import COORDINATOR, DOMAIN
from custom_components.eedomus.eedomus_client import EedomusClient

from .fake_box import FakeEedomusBox


@pytest.fixture
def hass_config_dir(tmp_path: Path) -> str:
    """Use a temporary config directory: the integration writes files there."""
    return str(tmp_path)


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Let Home Assistant load custom_components/eedomus in every test."""


@pytest.fixture(autouse=True)
async def core_components(
    hass: HomeAssistant, auto_enable_custom_integrations: None
) -> None:
    """Set up the HTTP server and neutralize the frontend dependencies.

    The integration registers HTTP views, so http must be there whether the
    manifest declares it or not. If the manifest depends on frontend, Home
    Assistant sets it up with everything it needs (lovelace, onboarding...):
    those are irrelevant here and marked as already set up.
    """
    assert await async_setup_component(hass, "http", {})
    frontend = await async_get_integration(hass, "frontend")
    for dependency in frontend.dependencies:
        if dependency not in ("http", "websocket_api"):
            hass.config.components.add(dependency)


@pytest.fixture
def box() -> Generator[FakeEedomusBox]:
    """Plug a fictitious eedomus box in place of the network."""
    fake_box = FakeEedomusBox()
    with (
        patch(
            "custom_components.eedomus.aiohttp_client.async_get_clientsession",
            return_value=fake_box,
        ),
        patch(
            "custom_components.eedomus.config_flow.async_get_clientsession",
            return_value=fake_box,
        ),
        # Class-level rate limiting state: it must not leak between tests,
        # which each have their own event loop.
        patch.object(EedomusClient, "_global_rate_limit_lock", None),
        patch.object(EedomusClient, "_global_last_request_time", 0.0),
    ):
        yield fake_box


@pytest.fixture
def entry_data(box: FakeEedomusBox) -> dict[str, Any]:
    """Return the config entry data pointing at the fictitious box."""
    return {
        "api_host": box.host,
        "api_user": box.api_user,
        "api_secret": box.api_secret,
        "api_eedomus": True,
        "enable_api_proxy": False,
        "history": False,
        "enable_panel": False,
        # No rate limiting: the box is in memory
        "min_request_delay": 0.0,
    }


@pytest.fixture
def entry_options() -> dict[str, Any]:
    """Return the config entry options; override to change them."""
    return {}


@pytest.fixture
def config_entry(
    hass: HomeAssistant, entry_data: dict[str, Any], entry_options: dict[str, Any]
) -> MockConfigEntry:
    """Add a config entry to Home Assistant, without setting it up."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Fake box",
        unique_id=f"eedomus_{entry_data['api_host']}",
        version=5,
        data=entry_data,
        options=entry_options,
    )
    entry.add_to_hass(hass)
    return entry


@pytest.fixture
async def init_integration(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> AsyncGenerator[MockConfigEntry]:
    """Set the integration up, and unload it at the end of the test.

    To start from another installation, alter `box` in a fixture requested
    before this one, or set `config_entry` up in the test itself.
    """
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    yield config_entry
    if config_entry.state is ConfigEntryState.LOADED:
        assert await hass.config_entries.async_unload(config_entry.entry_id)
        await hass.async_block_till_done()


@pytest.fixture
def full_refresh(
    hass: HomeAssistant, init_integration: MockConfigEntry
) -> Callable[[], Awaitable[None]]:
    """Return a function running a full refresh from the box."""

    async def _full_refresh() -> None:
        coordinator = hass.data[DOMAIN][init_integration.entry_id][COORDINATOR]
        coordinator._full_refresh_needed = True
        await coordinator.async_refresh()
        await hass.async_block_till_done()

    return _full_refresh
