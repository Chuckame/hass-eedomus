"""Peripherals that are on the box but have no value, or cannot be reached."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

import pytest
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant, State
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.eedomus.const import COORDINATOR, DOMAIN

from .fake_box import (
    BATTERY_ID,
    DIMMER_ID,
    MULTI_PARENT_ID,
    RELAY_ID,
    SELECT_ID,
    TEMPERATURE_ID,
    FakeEedomusBox,
)

SHUTTER_ID = "1000030"
THERMOSTAT_ID = "1000031"
TEXT_ID = "1000032"
RGBW_ID = "1000040"
METER_ID = 1000050
DOOR_ID = "1000060"

# Entity of each peripheral, with a value of the box and the state it gives
ENTITIES = {
    f"light.eedomus_{RELAY_ID}": (RELAY_ID, "100", "on"),
    f"light.eedomus_{DIMMER_ID}": (DIMMER_ID, "50", "on"),
    f"switch.eedomus_{MULTI_PARENT_ID}": (MULTI_PARENT_ID, "100", "on"),
    f"binary_sensor.eedomus_{BATTERY_ID}": (BATTERY_ID, "100", "on"),
    f"sensor.eedomus_{TEMPERATURE_ID}": (TEMPERATURE_ID, "20.5", "20.5"),
    f"select.eedomus_{SELECT_ID}": (SELECT_ID, "1", "Reading"),
    f"cover.eedomus_{SHUTTER_ID}": (SHUTTER_ID, "50", "open"),
    f"climate.eedomus_{THERMOSTAT_ID}": (THERMOSTAT_ID, "100", "heat"),
    f"sensor.eedomus_{TEXT_ID}": (TEXT_ID, "Rain", "Rain"),
    f"light.eedomus_{RGBW_ID}": (RGBW_ID, "60", "on"),
    f"binary_sensor.eedomus_{DOOR_ID}": (DOOR_ID, "100", "on"),
}

# Function giving a value to every peripheral of ENTITIES
SetAll = Callable[[str | None], Awaitable[None]]


@pytest.fixture
def box(box: FakeEedomusBox) -> FakeEedomusBox:
    """Add the types of peripherals the default installation lacks."""
    box.add(SHUTTER_ID, "Shutter", "48", last_value="50")
    box.add(
        THERMOSTAT_ID,
        "Heating",
        "38",
        value_type="list",
        values=[
            {"value": "0", "description": "Arrêt"},
            {"value": "100", "description": "Marche"},
        ],
        last_value="100",
    )
    box.add(TEXT_ID, "Day type", "84", value_type="string", last_value="Rain")
    # A Z-Wave binary sensor of a usage the mapping does not know
    box.add(
        DOOR_ID,
        "Door",
        "96",
        value_type="list",
        values=[{"value": "0"}, {"value": "100"}],
        GENERIC="20",
        last_value="100",
    )
    box.add(RGBW_ID, "Strip", "1", last_value="60")
    for channel in range(1, 5):
        box.add(
            f"{int(RGBW_ID) + channel}",
            f"Strip channel {channel}",
            "1",
            parent_periph_id=RGBW_ID,
            last_value="60",
        )
    return box


@pytest.fixture
def set_all(
    hass: HomeAssistant, box: FakeEedomusBox, init_integration: MockConfigEntry
) -> SetAll:
    """Return a function giving a value to every peripheral, None for its own."""

    async def _set_all(value: str | None) -> None:
        for periph_id, usual, _ in ENTITIES.values():
            box.update(periph_id, last_value=usual if value is None else value)
        coordinator = hass.data[DOMAIN][init_integration.entry_id][COORDINATOR]
        await coordinator.async_refresh()
        await hass.async_block_till_done()

    return _set_all


def states(hass: HomeAssistant) -> dict[str, str | None]:
    """Return the states of the entities of ENTITIES."""
    found: dict[str, State | None] = {name: hass.states.get(name) for name in ENTITIES}
    return {name: state and state.state for name, state in found.items()}


USUAL = {name: state for name, (_, _, state) in ENTITIES.items()}


async def test_usual_values(hass: HomeAssistant, set_all: SetAll) -> None:
    """Each entity has the expected type and state."""
    await set_all(None)
    assert states(hass) == USUAL


async def test_no_value(hass: HomeAssistant, set_all: SetAll) -> None:
    """Without a value, the state is unknown, until there is one again."""
    await set_all("")
    assert states(hass) == dict.fromkeys(ENTITIES, STATE_UNKNOWN)
    await set_all(None)
    assert states(hass) == USUAL


@pytest.mark.parametrize("value", ["unreachable", "-9999"])
async def test_unreachable(hass: HomeAssistant, set_all: SetAll, value: str) -> None:
    """A peripheral the box cannot reach is unavailable, until it can again."""
    await set_all(value)
    assert states(hass) == dict.fromkeys(ENTITIES, STATE_UNAVAILABLE)
    await set_all(None)
    assert states(hass) == USUAL


async def test_unreachable_text(
    hass: HomeAssistant, box: FakeEedomusBox, set_all: SetAll
) -> None:
    """The text of the value list may tell that the box cannot reach it."""
    entity_id = f"light.eedomus_{RELAY_ID}"
    coordinator = next(iter(hass.data[DOMAIN].values()))[COORDINATOR]
    box.peripherals[RELAY_ID]["values"].append(
        {"value": "7", "description": "Non joignable"}
    )
    box.update(RELAY_ID, last_value="7", last_value_text="On")
    coordinator._full_refresh_needed = True
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(entity_id).state == STATE_UNAVAILABLE

    # The value wins over a text that is late
    box.update(RELAY_ID, last_value="100", last_value_text="Non joignable")
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(entity_id).state == "on"


@pytest.mark.parametrize("value", ["", "unreachable"])
async def test_at_startup(
    hass: HomeAssistant,
    box: FakeEedomusBox,
    config_entry: MockConfigEntry,
    value: str,
) -> None:
    """Every entity is created even if there is no value at startup."""
    for periph_id, _, _ in ENTITIES.values():
        box.update(periph_id, last_value=value)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    expected = STATE_UNAVAILABLE if value else STATE_UNKNOWN
    assert states(hass) == dict.fromkeys(ENTITIES, expected)


async def test_other_peripherals_follow(hass: HomeAssistant, set_all: SetAll) -> None:
    """The level of the battery stays: it was read while it could be reached."""
    await set_all("unreachable")
    assert hass.states.get(f"sensor.eedomus_{BATTERY_ID}_battery").state == "80"


async def test_box_down(
    hass: HomeAssistant, box: FakeEedomusBox, set_all: SetAll
) -> None:
    """Every entity is unavailable when the box itself is."""
    coordinator = next(iter(hass.data[DOMAIN].values()))[COORDINATOR]
    box.fail("connection")
    coordinator._failing_since = -1000.0
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert states(hass) == dict.fromkeys(ENTITIES, STATE_UNAVAILABLE)


async def test_rgbw_follows_the_box(hass: HomeAssistant, set_all: SetAll) -> None:
    """An RGBW light turned on or off from the box shows it at once."""
    entity_id = f"light.eedomus_{RGBW_ID}"
    await set_all("0")
    assert hass.states.get(entity_id).state == "off"
    await set_all("60")
    assert hass.states.get(entity_id).state == "on"
    assert hass.states.get(entity_id).attributes["brightness"] == 153


@pytest.mark.parametrize(
    ("values", "total"),
    [
        (("1", "2", "4"), "7.0"),
        (("1", "", "-9999"), "1.0"),
        (("", "2", "4"), "6.0"),
        (("", "", "-9999"), STATE_UNKNOWN),
    ],
)
async def test_meter_with_channels(
    hass: HomeAssistant,
    box: FakeEedomusBox,
    config_entry: MockConfigEntry,
    values: tuple[str, str, str],
    total: str,
) -> None:
    """The total of a meter leaves out the channels that have no value."""
    for number, value in enumerate(values):
        box.add(
            f"{METER_ID + number}",
            f"Meter {number}",
            "26",
            unit="Wh",
            parent_periph_id=str(METER_ID) if number else "",
            last_value=value,
        )
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(f"sensor.eedomus_{METER_ID}").state == total
