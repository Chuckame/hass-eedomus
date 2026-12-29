"""Setup, entities and unload of the integration in a real Home Assistant."""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

import pytest
from homeassistant.components.light import ATTR_SUPPORTED_COLOR_MODES, ColorMode
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.eedomus import coordinator as coordinator_module
from custom_components.eedomus.const import DOMAIN

from .fake_box import (
    BATTERY_ID,
    DIMMER_ID,
    MULTI_CHILD_1_ID,
    MULTI_CHILD_2_ID,
    MULTI_PARENT_ID,
    RELAY_ID,
    SELECT_ID,
    TEMPERATURE_ID,
    FakeEedomusBox,
)

# (domain, unique_id without the config entry prefix): state
EXPECTED_ENTITIES = {
    ("light", RELAY_ID): "off",
    ("light", DIMMER_ID): "on",
    ("sensor", TEMPERATURE_ID): "20.5",
    ("switch", MULTI_PARENT_ID): "off",
    ("switch", MULTI_CHILD_1_ID): "on",
    ("switch", MULTI_CHILD_2_ID): "off",
    ("binary_sensor", BATTERY_ID): "off",
    ("sensor", f"{BATTERY_ID}_battery"): "80",
    ("select", f"{SELECT_ID}_select"): "Reading",
    # Noon in the time zone of the tests, US/Pacific
    **{
        ("sensor", f"{periph_id}_last_contact"): "2026-01-01T20:00:00+00:00"
        for periph_id in (RELAY_ID, DIMMER_ID, MULTI_PARENT_ID, BATTERY_ID)
    },
}


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Set a config entry up and wait for its entities."""
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


def _state(hass: HomeAssistant, entry: MockConfigEntry, domain: str, key: str):
    """Return the state of an entity from its unique_id, None if missing."""
    entity_id = er.async_get(hass).async_get_entity_id(
        domain, DOMAIN, f"{entry.entry_id}_{key}"
    )
    return hass.states.get(entity_id) if entity_id else None


def _patch_mapping(periph_id: str, mapping: dict[str, Any]):
    """Force the mapping computed for one peripheral."""
    real = coordinator_module.map_device_to_ha_entity

    def _map(device_data, *args, **kwargs):
        if device_data["periph_id"] == periph_id:
            return mapping
        return real(device_data, *args, **kwargs)

    return patch.object(coordinator_module, "map_device_to_ha_entity", _map)


async def test_setup_creates_the_entities(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    entity_registry: er.EntityRegistry,
) -> None:
    """The entry loads; every peripheral has its entity and unique_id."""
    assert init_integration.state is ConfigEntryState.LOADED

    prefix = f"{init_integration.entry_id}_"
    entities = {}
    for entity in er.async_entries_for_config_entry(
        entity_registry, init_integration.entry_id
    ):
        assert entity.unique_id.startswith(prefix)
        key = entity.unique_id.removeprefix(prefix)
        # The box diagnostic sensors (eedomus_...) are not peripherals
        if not key.startswith("eedomus_"):
            entities[(entity.domain, key)] = hass.states.get(entity.entity_id).state

    assert entities == EXPECTED_ENTITIES


async def test_unload_and_set_up_again(
    hass: HomeAssistant, init_integration: MockConfigEntry
) -> None:
    """Unloading frees the entry, which can then be set up again."""
    assert await hass.config_entries.async_unload(init_integration.entry_id)
    await hass.async_block_till_done()

    assert init_integration.state is ConfigEntryState.NOT_LOADED
    assert init_integration.entry_id not in hass.data[DOMAIN]
    assert _state(hass, init_integration, "light", RELAY_ID).state == STATE_UNAVAILABLE

    await _setup(hass, init_integration)

    assert init_integration.state is ConfigEntryState.LOADED
    assert _state(hass, init_integration, "light", RELAY_ID).state == "off"


async def test_unreachable_box_is_retried(
    hass: HomeAssistant, box: FakeEedomusBox, config_entry: MockConfigEntry
) -> None:
    """An unreachable box puts the entry in retry, until it answers."""
    box.fail("connection")
    await _setup(hass, config_entry)
    assert config_entry.state is ConfigEntryState.SETUP_RETRY

    box.recover()
    await hass.config_entries.async_reload(config_entry.entry_id)
    await hass.async_block_till_done()
    assert config_entry.state is ConfigEntryState.LOADED


async def test_refresh_reads_the_box(
    hass: HomeAssistant,
    box: FakeEedomusBox,
    init_integration: MockConfigEntry,
    full_refresh,
) -> None:
    """A refresh reflects the values of the box."""
    box.update(TEMPERATURE_ID, last_value="23.1")
    box.update(RELAY_ID, last_value="100")
    await full_refresh()

    assert _state(hass, init_integration, "sensor", TEMPERATURE_ID).state == "23.1"
    assert _state(hass, init_integration, "light", RELAY_ID).state == "on"


async def test_lights_without_any_light_parent(
    hass: HomeAssistant, box: FakeEedomusBox, config_entry: MockConfigEntry
) -> None:
    """A single light, without any parent at all, sets up.

    Regression: a debug log read a variable only assigned when some
    peripheral had a light parent, which killed the whole light platform.
    """
    box.clear()
    box.add(RELAY_ID, "Lone lamp", "1", last_value="100")
    await _setup(hass, config_entry)

    assert _state(hass, config_entry, "light", RELAY_ID).state == "on"


async def test_parent_missing_from_the_box(
    hass: HomeAssistant, box: FakeEedomusBox, config_entry: MockConfigEntry
) -> None:
    """A child whose parent the box does not report breaks no platform."""
    box.remove(MULTI_PARENT_ID)
    await _setup(hass, config_entry)

    for (domain, key), state in EXPECTED_ENTITIES.items():
        if not key.startswith(MULTI_PARENT_ID):
            assert _state(hass, config_entry, domain, key).state == state


async def test_parent_without_mapping(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    """A parent left without any HA mapping breaks no platform."""
    with _patch_mapping(MULTI_PARENT_ID, {}):
        await _setup(hass, config_entry)

    for (domain, key), state in EXPECTED_ENTITIES.items():
        if key != MULTI_PARENT_ID:
            assert _state(hass, config_entry, domain, key).state == state


async def test_light_without_subtype(
    hass: HomeAssistant, config_entry: MockConfigEntry
) -> None:
    """A light mapping whose subtype is None gives an on/off light."""
    mapping = {"ha_entity": "light", "ha_subtype": None, "justification": "test"}
    with _patch_mapping(RELAY_ID, mapping):
        await _setup(hass, config_entry)

    state = _state(hass, config_entry, "light", RELAY_ID)
    assert state.attributes[ATTR_SUPPORTED_COLOR_MODES] == [ColorMode.ONOFF]


@pytest.mark.parametrize("entry_options", [{"enable_panel": True}])
async def test_setup_with_the_panel(
    hass: HomeAssistant, init_integration: MockConfigEntry
) -> None:
    """The sidebar panel, on by default for users, registers."""
    assert init_integration.state is ConfigEntryState.LOADED
    assert "eedomus-config" in hass.data["frontend_panels"]


@pytest.mark.parametrize("entry_options", [{"history": True}])
async def test_setup_with_history(
    hass: HomeAssistant, init_integration: MockConfigEntry
) -> None:
    """The history option sets up and unloads cleanly."""
    assert init_integration.state is ConfigEntryState.LOADED
