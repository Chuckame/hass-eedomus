"""The names of the devices and entities follow the box, unless customized."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.eedomus.const import DOMAIN

from .fake_box import (
    BATTERY_ID,
    MULTI_CHILD_1_ID,
    MULTI_PARENT_ID,
    SELECT_ID,
    TEMPERATURE_ID,
    FakeEedomusBox,
)

Refresh = Callable[[], Awaitable[None]]

TEMPERATURE = f"sensor.eedomus_{TEMPERATURE_ID}"
BATTERY = f"sensor.eedomus_{BATTERY_ID}_battery"


def _device(hass: HomeAssistant, entry: MockConfigEntry, periph_id: str):
    """Return the device of a peripheral."""
    identifier = (DOMAIN, f"{entry.entry_id}_{periph_id}")
    for device in dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id):
        if identifier in device.identifiers:
            return device
    raise AssertionError(f"no device for {periph_id}")


def _entity_id(hass: HomeAssistant, periph_id: str) -> str:
    """Return the entity of a peripheral, whatever its domain."""
    (entity_id,) = (
        state.entity_id
        for state in hass.states.async_all()
        if state.entity_id.endswith(f".eedomus_{periph_id}")
    )
    return entity_id


def _name(hass: HomeAssistant, entity_id: str) -> str:
    """Return the displayed name of an entity."""
    return hass.states.get(entity_id).attributes["friendly_name"]


async def test_initial_names(
    hass: HomeAssistant, init_integration: MockConfigEntry
) -> None:
    """The names displayed are those of the box, without repetition."""
    assert _name(hass, TEMPERATURE) == "Office temperature"
    assert _name(hass, BATTERY) == "Cellar motion Battery"
    channel = _entity_id(hass, MULTI_CHILD_1_ID)
    assert _name(hass, channel) == "Double relay Channel 1"
    assert er.async_get(hass).async_get(channel).original_name == "Channel 1"


@pytest.mark.parametrize("periph_id", [TEMPERATURE_ID, SELECT_ID])
async def test_renamed_on_the_box(
    hass: HomeAssistant,
    box: FakeEedomusBox,
    init_integration: MockConfigEntry,
    full_refresh: Refresh,
    periph_id: str,
) -> None:
    """The device and its entity take the new name without a reload."""
    entity_id = _entity_id(hass, periph_id)
    box.update(periph_id, name="New name")
    await full_refresh()

    assert _device(hass, init_integration, periph_id).name == "New name"
    assert _name(hass, entity_id) == "New name"


async def test_room_added_by_the_box(
    hass: HomeAssistant,
    box: FakeEedomusBox,
    init_integration: MockConfigEntry,
    full_refresh: Refresh,
) -> None:
    """The room the box adds to the names is not displayed."""
    channel = _entity_id(hass, MULTI_CHILD_1_ID)
    box.update(TEMPERATURE_ID, name="Temperature Office")
    box.update(BATTERY_ID, name="Motion Cellar 2")
    box.update(MULTI_PARENT_ID, name="Relay Garage")
    box.update(MULTI_CHILD_1_ID, name="Relay channel 1 Garage")
    await full_refresh()

    assert _device(hass, init_integration, TEMPERATURE_ID).name == "Temperature"
    assert _name(hass, TEMPERATURE) == "Temperature"
    assert _name(hass, BATTERY) == "Motion 2 Battery"
    assert _device(hass, init_integration, MULTI_PARENT_ID).name == "Relay"
    assert _name(hass, channel) == "Relay Channel 1"


async def test_derived_names_follow(
    hass: HomeAssistant,
    box: FakeEedomusBox,
    init_integration: MockConfigEntry,
    full_refresh: Refresh,
) -> None:
    """The battery and the children follow the peripheral they build on."""
    channel = _entity_id(hass, MULTI_CHILD_1_ID)
    box.update(BATTERY_ID, name="Attic motion")
    box.update(MULTI_PARENT_ID, name="Relay")
    box.update(MULTI_CHILD_1_ID, name="Gate")
    await full_refresh()

    assert _name(hass, BATTERY) == "Attic motion Battery"
    assert _name(hass, channel) == "Relay Gate"


async def test_custom_entity_name(
    hass: HomeAssistant,
    box: FakeEedomusBox,
    init_integration: MockConfigEntry,
    full_refresh: Refresh,
) -> None:
    """A custom entity name stays; resetting it gives the current box name."""
    registry = er.async_get(hass)
    registry.async_update_entity(BATTERY, name="My battery")
    box.update(BATTERY_ID, name="Attic motion")
    await full_refresh()
    assert registry.async_get(BATTERY).name == "My battery"
    assert "My battery" in _name(hass, BATTERY)

    registry.async_update_entity(BATTERY, name=None)
    await hass.async_block_till_done()
    assert _name(hass, BATTERY) == "Attic motion Battery"


async def test_custom_device_name(
    hass: HomeAssistant,
    box: FakeEedomusBox,
    init_integration: MockConfigEntry,
    full_refresh: Refresh,
) -> None:
    """A custom device name stays; resetting it is enough for its entities."""
    devices = dr.async_get(hass)
    device_id = _device(hass, init_integration, BATTERY_ID).id
    devices.async_update_device(device_id, name_by_user="My detector")
    await hass.async_block_till_done()
    assert er.async_get(hass).async_get(BATTERY).name is None

    box.update(BATTERY_ID, name="Attic motion")
    await full_refresh()
    assert devices.async_get(device_id).name_by_user == "My detector"
    assert _name(hass, BATTERY) == "My detector Battery"

    devices.async_update_device(device_id, name_by_user=None)
    await hass.async_block_till_done()
    assert _name(hass, _entity_id(hass, BATTERY_ID)) == "Attic motion"
    assert _name(hass, BATTERY) == "Attic motion Battery"


async def test_custom_names_survive_a_reload(
    hass: HomeAssistant, init_integration: MockConfigEntry
) -> None:
    """Reloading the integration keeps the custom names."""
    device_id = _device(hass, init_integration, TEMPERATURE_ID).id
    dr.async_get(hass).async_update_device(device_id, name_by_user="My room")
    er.async_get(hass).async_update_entity(BATTERY, name="My battery")
    assert await hass.config_entries.async_reload(init_integration.entry_id)
    await hass.async_block_till_done()

    assert _name(hass, TEMPERATURE) == "My room"
    assert er.async_get(hass).async_get(BATTERY).name == "My battery"
