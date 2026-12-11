"""Thermostats in a real Home Assistant."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.const import STATE_UNKNOWN
from homeassistant.core import HomeAssistant, State
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.eedomus.const import COORDINATOR, DOMAIN

from .fake_box import FakeEedomusBox

THERMOSTAT_ID = "1000020"

ON_OFF = {"0": "Arrêt", "100": "Marche"}
PILOT_WIRE = {"0": "Arrêt", "1": "Hors gel", "2": "Éco", "3": "Confort"}
OTHER_PILOT_WIRE = {
    "10": "CONFORT",
    "20": "Confort -1",
    "30": "Mode eco",
    "40": "Hors-gel",
    "50": "ARRET",
    "60": "Auto",
}
ENGLISH = {"0": "On", "1": "Off"}
SETPOINTS = {"0": "Arrêt", "7": "Hors gel", "19": "19°C", "21": ""}


@pytest.fixture
def usage_id() -> str:
    """Return the usage of the thermostat."""
    return "38"


@pytest.fixture
def values() -> dict[str, str]:
    """Return the value list of the thermostat; override to change it."""
    return ON_OFF


@pytest.fixture
def box(box: FakeEedomusBox, usage_id: str, values: dict[str, str]) -> FakeEedomusBox:
    """Add a thermostat."""
    box.add(
        THERMOSTAT_ID,
        "Heating",
        usage_id,
        value_type="list" if values else "float",
        values=[{"value": k, "description": v} for k, v in values.items()],
        last_value=next(iter(values), "0"),
    )
    return box


@pytest.fixture
def show(hass: HomeAssistant, box: FakeEedomusBox, init_integration: MockConfigEntry):
    """Return a function giving a value to the thermostat, if any, and its state."""

    async def _show(value: str | None = None) -> State:
        if value is not None:
            box.update(THERMOSTAT_ID, last_value=value)
        coordinator = hass.data[DOMAIN][init_integration.entry_id][COORDINATOR]
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        return hass.states.get(f"climate.eedomus_{THERMOSTAT_ID}")

    return _show


async def _set_mode(hass: HomeAssistant, mode: str) -> None:
    """Choose a mode from Home Assistant."""
    data = {"entity_id": f"climate.eedomus_{THERMOSTAT_ID}", "hvac_mode": mode}
    await hass.services.async_call("climate", "set_hvac_mode", data, blocking=True)
    await hass.async_block_till_done()


@pytest.mark.parametrize("usage_id", ["19", "20", "38"])
async def test_mode_set_from_home_assistant(
    hass: HomeAssistant, box: FakeEedomusBox, show
) -> None:
    """The mode is still there after the next poll."""
    assert (await show()).state == "off"
    await _set_mode(hass, "heat")
    assert box.peripherals[THERMOSTAT_ID]["last_value"] == "100"
    state = await show()
    assert state.state == "heat"
    # 100 is not a temperature
    assert state.attributes["temperature"] == 19

    await _set_mode(hass, "off")
    assert box.peripherals[THERMOSTAT_ID]["last_value"] == "0"
    assert (await show()).state == "off"


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        (ON_OFF, {"100": "heat", "0": "off"}),
        (PILOT_WIRE, {"3": "heat", "0": "off", "2": "heat", "1": "heat"}),
        (
            OTHER_PILOT_WIRE,
            {"50": "off", "10": "heat", "20": "heat", "30": "heat", "40": "heat"},
        ),
        # The text wins over the value
        (ENGLISH, {"1": "off", "0": "heat"}),
        # No text
        ({"0": "", "1": ""}, {"1": "heat", "0": "off"}),
        ({}, {"1": "heat", "0": "off"}),
    ],
)
async def test_mode_of_the_box(show, expected: dict[str, str]) -> None:
    """The text of the value tells the mode."""
    for value, mode in expected.items():
        state = await show(value)
        assert (value, state.state) == (value, mode)
        assert state.attributes["temperature"] == 19


@pytest.mark.parametrize("values", [OTHER_PILOT_WIRE])
async def test_unclear_mode(show) -> None:
    """A value that does not tell the mode leaves it as it is."""
    for value, mode in (("10", "heat"), ("60", "heat"), ("50", "off"), ("60", "off")):
        assert (await show(value)).state == mode


class TestUnclearAtStartup:
    """The mode cannot be told at the startup."""

    @pytest.fixture
    def values(self) -> dict[str, str]:
        """Return a list whose first value is unclear."""
        return {"60": "Auto", "10": "Confort"}

    async def test_unknown(self, show) -> None:
        """It is unknown until it can be told."""
        assert (await show()).state == STATE_UNKNOWN
        assert (await show("10")).state == "heat"


@pytest.mark.parametrize("usage_id", ["15"])
@pytest.mark.parametrize("values", [SETPOINTS, {}])
async def test_setpoint(show, values: dict[str, Any]) -> None:
    """The value of a temperature setpoint is a temperature."""
    for value, temperature in (("19", 19), ("21", 21), ("7", 7)):
        state = await show(value)
        assert (state.state, state.attributes["temperature"]) == ("heat", temperature)
    # Off is not a temperature
    state = await show("0")
    assert (state.state, state.attributes["temperature"]) == ("off", 7)
