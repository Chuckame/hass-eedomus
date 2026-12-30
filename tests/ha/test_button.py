"""Brief contact openings exposed as buttons, in a real Home Assistant."""

from __future__ import annotations

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from .fake_box import FakeEedomusBox

GATE_ID = "1000080"
GATE_TEMPERATURE_ID = "1000081"
ENTITY_ID = f"button.eedomus_{GATE_ID}"


@pytest.fixture
def box(box: FakeEedomusBox) -> FakeEedomusBox:
    """Add a gate, with the temperature its module reports."""
    box.add(
        GATE_ID,
        "Gate contact",
        "90",
        usage_name="Ouverture (Contact bref)",
        value_type="list",
        values=[
            {"value": "0", "description": "Closed", "icon": "door_closed.png"},
            {"value": "100", "description": "Open", "icon": "door_open.png"},
        ],
        last_value="0",
        GENERIC="10",
        SUPPORTED_CLASSES="94:2,134:2,32:1,39:1,37:1",
    )
    box.add(
        GATE_TEMPERATURE_ID,
        "Gate temperature",
        "7",
        parent_periph_id=GATE_ID,
        unit="°C",
        last_value="12.5",
    )
    return box


async def _press(hass: HomeAssistant) -> None:
    await hass.services.async_call(
        "button", "press", {"entity_id": ENTITY_ID}, blocking=True
    )


async def test_press(
    hass: HomeAssistant, box: FakeEedomusBox, init_integration: MockConfigEntry
) -> None:
    """A press sends 100, once; nothing is sent before."""
    assert hass.states.get(ENTITY_ID).state == "unknown"
    assert hass.states.get(f"sensor.eedomus_{GATE_ID}") is None
    assert hass.states.get(f"sensor.eedomus_{GATE_TEMPERATURE_ID}").state == "12.5"
    assert box.called("periph.value") == []

    await _press(hass)
    calls = box.called("periph.value")
    assert [(c["periph_id"], c["value"]) for c in calls] == [(GATE_ID, "100")]
    assert hass.states.get(ENTITY_ID).state != "unknown"


@pytest.mark.parametrize("failure", ["connection", "timeout", "http_error", "auth"])
async def test_press_failure(
    hass: HomeAssistant,
    box: FakeEedomusBox,
    init_integration: MockConfigEntry,
    failure: str,
) -> None:
    """The user is told that the gate did not move."""
    box.fail(failure, "periph.value")
    with pytest.raises(HomeAssistantError):
        await _press(hass)


async def test_former_sensor_moves(
    hass: HomeAssistant,
    box: FakeEedomusBox,
    config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
) -> None:
    """The sensor of the former releases becomes the button, as customized."""
    box.update(GATE_ID, usage_id="96")  # unknown to the mapping, as 90 was
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    sensor_id = f"sensor.eedomus_{GATE_ID}"
    entity_registry.async_update_entity(sensor_id, name="My gate")

    for usage, present, absent in (
        ("90", ENTITY_ID, sensor_id),
        ("96", sensor_id, ENTITY_ID),
    ):
        box.update(GATE_ID, usage_id=usage)
        await hass.config_entries.async_reload(config_entry.entry_id)
        await hass.async_block_till_done()
        assert entity_registry.async_get(present).name == "My gate"
        assert entity_registry.async_get(absent) is None

    assert await hass.config_entries.async_unload(config_entry.entry_id)
    await hass.async_block_till_done()
