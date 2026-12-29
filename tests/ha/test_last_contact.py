"""Last contact of the devices, and silent devices, in a real Home Assistant."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import pytest
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import InvalidData
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.eedomus.const import COORDINATOR, DOMAIN

from .fake_box import (
    BATTERY_ID,
    MULTI_CHILD_1_ID,
    MULTI_CHILD_2_ID,
    MULTI_PARENT_ID,
    RELAY_ID,
    SELECT_ID,
    TEMPERATURE_ID,
    FakeEedomusBox,
)

MOTION = f"binary_sensor.eedomus_{BATTERY_ID}"
BATTERY = f"sensor.eedomus_{BATTERY_ID}_battery"
RELAY = f"light.eedomus_{RELAY_ID}"
CHANNELS = [
    f"switch.eedomus_{periph_id}"
    for periph_id in (MULTI_PARENT_ID, MULTI_CHILD_1_ID, MULTI_CHILD_2_ID)
]
ON_BOTH = {"unavailable_after_battery": 48, "unavailable_after_mains": 2}


def _ago(hours: float) -> datetime:
    """Return a date in the past, to the second."""
    return (dt_util.now() - timedelta(hours=hours)).replace(microsecond=0)


def _box_date(date: datetime) -> str:
    """Write a date like the box."""
    return date.strftime("%Y-%m-%d %H:%M:%S")


@pytest.fixture(autouse=True)
def recent_values(box: FakeEedomusBox) -> None:
    """Have every peripheral changed one hour ago."""
    for periph_id in box.peripherals:
        box.update(periph_id, last_value_change=_box_date(_ago(1)))


def _unavailable(hass: HomeAssistant, *entity_ids: str) -> list[bool]:
    """Return which entities are unavailable."""
    return [hass.states.get(name).state == STATE_UNAVAILABLE for name in entity_ids]


def _contact(hass: HomeAssistant, periph_id: str):
    """Return the state of a last contact sensor."""
    return hass.states.get(f"sensor.eedomus_{periph_id}_last_contact")


async def test_sensor(
    hass: HomeAssistant, box: FakeEedomusBox, init_integration, full_refresh
) -> None:
    """The sensor gives the most recent date among the channels of a module."""
    date = _ago(0.5)
    box.update(MULTI_CHILD_2_ID, last_value_change=_box_date(date))
    await full_refresh()
    state = _contact(hass, MULTI_PARENT_ID)
    assert dt_util.parse_datetime(state.state) == date
    assert state.attributes["power_source"] == "mains"
    assert _contact(hass, BATTERY_ID).attributes["power_source"] == "battery"
    # One per device, and none for what is not known to be a module
    for periph_id in (MULTI_CHILD_1_ID, SELECT_ID, TEMPERATURE_ID):
        assert _contact(hass, periph_id) is None


@pytest.mark.parametrize(
    ("fields", "source"),
    [
        ({"NODE": "20", "SUPPORTED_CLASSES": "48,128,132"}, "battery"),
        ({"NODE": "20", "SUPPORTED_CLASSES": "94:2,128:1"}, "battery"),
        ({"NODE": "20", "SUPPORTED_CLASSES": "37,1280"}, "mains"),
        ({"ext_addr": "00", "power_source": "3"}, "battery"),
        ({"ext_addr": "00", "power_source": "1"}, "mains"),
    ],
)
async def test_power_source(
    hass: HomeAssistant,
    box: FakeEedomusBox,
    config_entry: MockConfigEntry,
    fields: dict[str, Any],
    source: str,
) -> None:
    """The identity of a module tells its power source without a level."""
    box.update(TEMPERATURE_ID, **fields)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert _contact(hass, TEMPERATURE_ID).attributes["power_source"] == source


async def test_never_silent_by_default(
    hass: HomeAssistant, box: FakeEedomusBox, init_integration, full_refresh
) -> None:
    """Without the options, an old value stays available."""
    for periph_id in box.peripherals:
        box.update(periph_id, last_value_change="2017-01-01 00:00:00")
    await full_refresh()
    assert not any(_unavailable(hass, MOTION, BATTERY, RELAY, *CHANNELS))


@pytest.mark.parametrize("entry_options", [ON_BOTH])
async def test_silent(
    hass: HomeAssistant, box: FakeEedomusBox, init_integration, full_refresh
) -> None:
    """Each power source has its delay, and a contact brings the device back."""
    for periph_id in box.peripherals:
        box.update(periph_id, last_value_change=_box_date(_ago(3)))
    await full_refresh()
    assert _unavailable(hass, MOTION, BATTERY, RELAY) == [False, False, True]
    assert all(_unavailable(hass, *CHANNELS))

    box.update(BATTERY_ID, last_value_change=_box_date(_ago(49)))
    for periph_id in (SELECT_ID, TEMPERATURE_ID):
        box.update(periph_id, last_value_change="2017-01-01 00:00:00")
    # A single channel is enough for the whole module
    box.update(MULTI_CHILD_1_ID, last_value_change=_box_date(_ago(1)))
    await full_refresh()
    assert all(_unavailable(hass, MOTION, BATTERY))
    assert _contact(hass, BATTERY_ID).state != STATE_UNAVAILABLE
    assert not any(_unavailable(hass, *CHANNELS))
    # Not modules
    assert not any(
        _unavailable(
            hass,
            f"select.eedomus_{SELECT_ID}",
            f"sensor.eedomus_{TEMPERATURE_ID}",
        )
    )

    box.update(BATTERY_ID, last_value_change=_box_date(_ago(0)))
    await full_refresh()
    assert not any(_unavailable(hass, MOTION, BATTERY))


@pytest.mark.parametrize("entry_options", [ON_BOTH])
async def test_no_date(
    hass: HomeAssistant, box: FakeEedomusBox, init_integration, full_refresh
) -> None:
    """A device without any date is not considered silent."""
    box.update(RELAY_ID, last_value_change="")
    await full_refresh()
    assert _unavailable(hass, RELAY) == [False]
    assert _contact(hass, RELAY_ID).state == "unknown"


async def test_loss_is_not_a_contact(
    hass: HomeAssistant, box: FakeEedomusBox, init_integration, full_refresh
) -> None:
    """The date at which the box lost a peripheral is not a contact."""
    before = _contact(hass, MULTI_PARENT_ID).state
    box.update(
        MULTI_CHILD_1_ID, last_value="-9999", last_value_change=_box_date(_ago(0))
    )
    await full_refresh()
    assert _contact(hass, MULTI_PARENT_ID).state == before


@pytest.mark.parametrize(
    "entry_options", [ON_BOTH | {"ignored_peripherals": [MULTI_CHILD_1_ID]}]
)
async def test_ignored_channel(
    hass: HomeAssistant, box: FakeEedomusBox, init_integration, full_refresh
) -> None:
    """An ignored channel is still a sign of life of its module."""
    for periph_id in (MULTI_PARENT_ID, MULTI_CHILD_2_ID):
        box.update(periph_id, last_value_change=_box_date(_ago(3)))
    await full_refresh()
    assert _unavailable(hass, CHANNELS[0], CHANNELS[2]) == [False, False]


@pytest.mark.parametrize("entry_options", [ON_BOTH])
async def test_push_of_the_same_value(
    hass: HomeAssistant, box: FakeEedomusBox, init_integration, full_refresh
) -> None:
    """A webhook call is a contact at once, even with an unchanged value."""
    box.update(RELAY_ID, last_value_change=_box_date(_ago(3)))
    await full_refresh()
    assert _unavailable(hass, RELAY) == [True]
    coordinator = hass.data[DOMAIN][init_integration.entry_id][COORDINATOR]
    assert coordinator.async_push_value(RELAY_ID, "0")
    await hass.async_block_till_done()
    assert _unavailable(hass, RELAY) == [False]
    # The next answers of the box still have the date of the last change
    await full_refresh()
    assert _unavailable(hass, RELAY) == [False]


async def test_options(hass: HomeAssistant, init_integration) -> None:
    """The delays are set in the options form, and cannot be negative."""
    options = hass.config_entries.options
    form = await options.async_init(init_integration.entry_id)
    with pytest.raises(InvalidData):
        await options.async_configure(
            form["flow_id"], {"unavailable_after_battery": -1}
        )
    await options.async_configure(form["flow_id"], ON_BOTH)
    await hass.async_block_till_done()
    assert ON_BOTH.items() <= init_integration.options.items()
