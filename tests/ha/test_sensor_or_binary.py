"""Sensors exposed as binary sensors, in a real Home Assistant."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import label_registry as lr
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.eedomus.mapping_registry import get_mapping_registry

from .fake_box import BATTERY_ID, TEMPERATURE_ID, FakeEedomusBox

DOOR_ID = "1000060"
CONTACT_ID = "1000061"
MULTI_ID = "1000062"
MULTI_TEMPERATURE_ID = "1000063"
MULTI_LUMINOSITY_ID = "1000064"
MULTI_TAMPER_ID = "1000065"
SMOKE_ID = "1000066"
FLOOD_ID = "1000067"
SHUTTER_ID = "1000068"
RELAY_ID = "1000069"
WINDOW_ID = "1000070"
HALL_MOTION_ID = "1000071"

# A usage the mapping does not know
UNKNOWN_USAGE = "96"


def _values(*pairs: tuple[str, str]) -> list[dict[str, str]]:
    return [{"value": value, "description": text, "icon": ""} for value, text in pairs]


OFF_ON = {"value_type": "list", "values": _values(("0", "Closed"), ("100", "Open"))}
# A Z-Wave binary sensor: generic type 0x20, command class 48
BINARY = {**OFF_ON, "GENERIC": "20", "SUPPORTED_CLASSES": "48,113,128,132"}
# One that also reports the vibrations
VIBRATION = {
    **BINARY,
    "values": _values(
        ("0", "Closed"), ("50", "Vibration"), ("60", "Tilt"), ("100", "Open")
    ),
}


@pytest.fixture
def box(box: FakeEedomusBox) -> FakeEedomusBox:
    """Add binary sensors, and what must not be taken for one."""
    box.add(
        DOOR_ID, "Back door", UNKNOWN_USAGE, **BINARY, last_value="100", battery="70"
    )
    box.add(
        CONTACT_ID,
        "Shed contact",
        UNKNOWN_USAGE,
        **OFF_ON,
        usage_name="Porte",
        GENERIC="",
        SUPPORTED_CLASSES="94:2,48:1",
        last_value="0",
    )
    # A multi-sensor: its children have no Z-Wave identity of their own
    box.add(MULTI_ID, "Hall multi", "37", **BINARY, last_value="0")
    for periph_id, name, usage, fields in (
        (MULTI_TEMPERATURE_ID, "Hall temperature", "7", {"unit": "°C"}),
        (MULTI_LUMINOSITY_ID, "Hall luminosity", "24", {"unit": "lx"}),
        (MULTI_TAMPER_ID, "Hall tamper", UNKNOWN_USAGE, OFF_ON),
    ):
        box.add(
            periph_id,
            name,
            usage,
            **fields,
            parent_periph_id=MULTI_ID,
            GENERIC="",
            SUPPORTED_CLASSES="",
            last_value="100",
        )
    box.add(SMOKE_ID, "Kitchen smoke", "27", **BINARY, last_value="0")
    box.add(FLOOD_ID, "Cellar flood", "36", **BINARY, last_value="0")
    box.add(SHUTTER_ID, "Kitchen shutter", "48", **BINARY, last_value="100")
    box.add(
        RELAY_ID,
        "Unknown relay",
        UNKNOWN_USAGE,
        **OFF_ON,
        GENERIC="10",
        SUPPORTED_CLASSES="37,39",
        last_value="100",
    )
    box.add(WINDOW_ID, "Window", UNKNOWN_USAGE, **VIBRATION, last_value="0")
    box.add(HALL_MOTION_ID, "Hall motion", "37", **VIBRATION, last_value="0")
    return box


def _domains(hass: HomeAssistant, entry: MockConfigEntry, periph_id: str) -> set:
    """Return the domains in which a peripheral has its main entity."""
    unique_id = f"{entry.entry_id}_{periph_id}"
    return {
        entity.domain
        for entity in er.async_entries_for_config_entry(
            er.async_get(hass), entry.entry_id
        )
        if entity.unique_id == unique_id
    }


async def _reload(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Reload a config entry."""
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED


async def _save(hass: HomeAssistant, entry: MockConfigEntry, **user_input: Any) -> None:
    """Submit the options form, which reloads the entry."""
    form = await hass.config_entries.options.async_init(entry.entry_id)
    await hass.config_entries.options.async_configure(form["flow_id"], user_input)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED


async def test_detected(hass: HomeAssistant, init_integration: MockConfigEntry) -> None:
    """On when open; the device class comes from the usage only."""
    door = hass.states.get(f"binary_sensor.eedomus_{DOOR_ID}")
    assert door.state == "on"
    assert "device_class" not in door.attributes
    contact = hass.states.get(f"binary_sensor.eedomus_{CONTACT_ID}")
    assert (contact.state, contact.attributes["device_class"]) == ("off", "door")
    for periph_id in (DOOR_ID, CONTACT_ID):
        assert _domains(hass, init_integration, periph_id) == {"binary_sensor"}
    # Its battery stays a sensor
    assert hass.states.get(f"sensor.eedomus_{DOOR_ID}_battery").state == "70"
    # The panel reads the final mapping: the last registration wins
    mappings = {m["periph_id"]: m["ha_entity"] for m in get_mapping_registry()}
    assert mappings[DOOR_ID] == "binary_sensor"


async def test_left_alone(
    hass: HomeAssistant, init_integration: MockConfigEntry
) -> None:
    """The children of a multi-sensor, the usages already mapped, an actuator."""
    expected = {
        MULTI_ID: "binary_sensor",
        MULTI_TEMPERATURE_ID: "sensor",
        MULTI_LUMINOSITY_ID: "sensor",
        MULTI_TAMPER_ID: "sensor",
        SMOKE_ID: "binary_sensor",
        FLOOD_ID: "binary_sensor",
        SHUTTER_ID: "cover",
        RELAY_ID: "sensor",
        TEMPERATURE_ID: "sensor",
        BATTERY_ID: "binary_sensor",
    }
    for periph_id, domain in expected.items():
        assert _domains(hass, init_integration, periph_id) == {domain}, periph_id
    for periph_id, device_class in ((MULTI_ID, "motion"), (SMOKE_ID, "smoke")):
        state = hass.states.get(f"binary_sensor.eedomus_{periph_id}")
        assert state.attributes["device_class"] == device_class
    assert hass.states.get(f"cover.eedomus_{SHUTTER_ID}").state == "open"


async def test_follows_the_box(
    hass: HomeAssistant,
    box: FakeEedomusBox,
    init_integration: MockConfigEntry,
    full_refresh,
) -> None:
    """Closed, then open again."""
    entity_id = f"binary_sensor.eedomus_{DOOR_ID}"
    for value, state in (("0", "off"), ("100", "on")):
        box.update(DOOR_ID, last_value=value)
        await full_refresh()
        assert hass.states.get(entity_id).state == state


@pytest.mark.parametrize("periph_id", [WINDOW_ID, HALL_MOTION_ID])
async def test_vibration(
    hass: HomeAssistant,
    box: FakeEedomusBox,
    init_integration: MockConfigEntry,
    full_refresh,
    periph_id: str,
) -> None:
    """A vibration is neither open nor closed: the state stays."""
    entity_id = f"binary_sensor.eedomus_{periph_id}"
    for value, state, text in (
        ("50", "off", "Vibration"),
        ("100", "on", "Open"),
        ("60", "on", "Tilt"),
        ("0", "off", "Closed"),
    ):
        box.update(periph_id, last_value=value, last_value_text=text)
        await full_refresh()
        shown = hass.states.get(entity_id)
        assert (shown.state, shown.attributes["eedomus_value"]) == (state, text)


@pytest.mark.parametrize("value", ["0", "100"])
async def test_vibration_at_startup(
    hass: HomeAssistant,
    box: FakeEedomusBox,
    init_integration: MockConfigEntry,
    full_refresh,
    value: str,
) -> None:
    """The state before the vibration is restored."""
    entity_id = f"binary_sensor.eedomus_{WINDOW_ID}"
    box.update(WINDOW_ID, last_value=value)
    await full_refresh()
    state = hass.states.get(entity_id).state
    box.update(WINDOW_ID, last_value="50")
    await _reload(hass, init_integration)
    assert hass.states.get(entity_id).state == state


async def test_values_deleted_on_the_box(
    hass: HomeAssistant,
    box: FakeEedomusBox,
    init_integration: MockConfigEntry,
    full_refresh,
) -> None:
    """Without its value list, a detector stays the same binary sensor."""
    box.update(WINDOW_ID, values=[], last_value_text="")
    await _reload(hass, init_integration)
    assert _domains(hass, init_integration, WINDOW_ID) == {"binary_sensor"}
    entity_id = f"binary_sensor.eedomus_{WINDOW_ID}"
    for value, state in (("100", "on"), ("50", "on"), ("0", "off")):
        box.update(WINDOW_ID, last_value=value)
        await full_refresh()
        shown = hass.states.get(entity_id)
        assert (shown.state, shown.attributes["eedomus_value"]) == (state, value)


async def test_vibration_never_seen_before(
    hass: HomeAssistant, box: FakeEedomusBox, config_entry: MockConfigEntry
) -> None:
    """Unknown rather than wrong, until it opens or closes."""
    box.update(WINDOW_ID, last_value="50")
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(f"binary_sensor.eedomus_{WINDOW_ID}").state == "unknown"
    assert await hass.config_entries.async_unload(config_entry.entry_id)
    await hass.async_block_till_done()


async def test_mapped_by_the_user(
    hass: HomeAssistant, hass_config_dir: str, config_entry: MockConfigEntry
) -> None:
    """A peripheral the custom mapping makes a sensor stays one."""
    path = Path(hass_config_dir) / "eedomus" / "custom_mapping.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "custom_specific_device_mappings:\n"
        f"  '{DOOR_ID}':\n"
        "    ha_entity: sensor\n"
        "    ha_subtype: ''\n"
        "    justification: Mine\n",
        encoding="utf-8",
    )
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    assert _domains(hass, config_entry, DOOR_ID) == {"sensor"}
    assert _domains(hass, config_entry, CONTACT_ID) == {"binary_sensor"}
    assert await hass.config_entries.async_unload(config_entry.entry_id)
    await hass.async_block_till_done()


class TestRegistry:
    """The sensor becomes the binary sensor, as customized, and back."""

    @staticmethod
    def _customize(hass: HomeAssistant, entity_id: str, name: str) -> dict[str, Any]:
        """Customize an entity; return what must be found again."""
        custom = {
            "name": name,
            "icon": "mdi:door",
            "area_id": ar.async_get(hass).async_get_or_create(name).id,
            "labels": {lr.async_get(hass).async_create(name).label_id},
            "aliases": [name],
            "hidden_by": er.RegistryEntryHider.USER,
        }
        registry = er.async_get(hass)
        registry.async_update_entity(entity_id, **custom)
        registry.async_update_entity_options(
            entity_id, "conversation", {"should_expose": False}
        )
        return custom

    @staticmethod
    def _assert_customized(
        hass: HomeAssistant, entity_id: str, custom: dict[str, Any]
    ) -> None:
        """Check the customizations of an entity."""
        entity = er.async_get(hass).async_get(entity_id)
        assert {key: getattr(entity, key) for key in custom} == custom
        assert entity.options["conversation"] == {"should_expose": False}
        assert hass.states.get(entity_id).name == custom["name"]

    async def test_detected_sensor(
        self,
        hass: HomeAssistant,
        box: FakeEedomusBox,
        init_integration: MockConfigEntry,
        entity_registry: er.EntityRegistry,
    ) -> None:
        """The sensor of the former releases moves, and back."""
        # What the former releases made of it
        box.update(DOOR_ID, GENERIC="", SUPPORTED_CLASSES="")
        await _reload(hass, init_integration)
        sensor = entity_registry.async_get(f"sensor.eedomus_{DOOR_ID}")
        custom = self._customize(hass, sensor.entity_id, "Door")
        entity_registry.async_update_entity_options(
            sensor.entity_id, "sensor", {"display_precision": 1}
        )

        box.update(DOOR_ID, GENERIC="20")
        await _reload(hass, init_integration)
        entity_id = f"binary_sensor.eedomus_{DOOR_ID}"
        self._assert_customized(hass, entity_id, custom)
        assert hass.states.get(entity_id).state == "on"
        moved = entity_registry.async_get(entity_id)
        assert moved.device_id == sensor.device_id
        assert "sensor" not in moved.options
        assert _domains(hass, init_integration, DOOR_ID) == {"binary_sensor"}

        # Renamed by the user, then a sensor again
        entity_registry.async_update_entity(
            entity_id, new_entity_id="binary_sensor.back_door"
        )
        await hass.async_block_till_done()
        box.update(DOOR_ID, GENERIC="")
        await _reload(hass, init_integration)
        self._assert_customized(hass, "sensor.back_door", custom)
        assert _domains(hass, init_integration, DOOR_ID) == {"sensor"}

    async def test_forced_sensor(
        self,
        hass: HomeAssistant,
        box: FakeEedomusBox,
        init_integration: MockConfigEntry,
        entity_registry: er.EntityRegistry,
    ) -> None:
        """Forced, then not any more; on for any value but 0."""
        sensor_id = f"sensor.eedomus_{TEMPERATURE_ID}"
        custom = self._customize(hass, sensor_id, "Office")
        entity_id = f"binary_sensor.eedomus_{TEMPERATURE_ID}"

        await _save(hass, init_integration, force_binary_sensor=[TEMPERATURE_ID])
        self._assert_customized(hass, entity_id, custom)
        assert hass.states.get(entity_id).state == "on"
        assert entity_registry.async_get(sensor_id) is None
        box.update(TEMPERATURE_ID, last_value="0")
        await _reload(hass, init_integration)
        assert hass.states.get(entity_id).state == "off"

        await _save(hass, init_integration, force_binary_sensor=[])
        self._assert_customized(hass, sensor_id, custom)
        assert hass.states.get(sensor_id).state == "0.0"
        assert _domains(hass, init_integration, TEMPERATURE_ID) == {"sensor"}

    async def test_shown_as(
        self,
        hass: HomeAssistant,
        init_integration: MockConfigEntry,
        entity_registry: er.EntityRegistry,
    ) -> None:
        """What the user shows it as stays, across reloads and moves."""
        entity_id = f"binary_sensor.eedomus_{DOOR_ID}"
        entity_registry.async_update_entity(entity_id, device_class="window")
        await hass.async_block_till_done()
        await _reload(hass, init_integration)
        assert hass.states.get(entity_id).attributes["device_class"] == "window"

        # Forced, it does not move: still a binary sensor
        await _save(hass, init_integration, force_binary_sensor=[DOOR_ID])
        assert hass.states.get(entity_id).attributes["device_class"] == "window"
        await _save(hass, init_integration, force_binary_sensor=[])
        assert hass.states.get(entity_id).attributes["device_class"] == "window"

    async def test_shown_as_after_a_round_trip(
        self,
        hass: HomeAssistant,
        init_integration: MockConfigEntry,
        entity_registry: er.EntityRegistry,
    ) -> None:
        """A sensor again, then a binary sensor: shown as before."""
        sensor_id = f"sensor.eedomus_{TEMPERATURE_ID}"
        entity_id = f"binary_sensor.eedomus_{TEMPERATURE_ID}"
        await _save(hass, init_integration, force_binary_sensor=[TEMPERATURE_ID])
        entity_registry.async_update_entity(entity_id, device_class="window")
        await hass.async_block_till_done()

        await _save(hass, init_integration, force_binary_sensor=[])
        # Not a device class of a sensor
        assert entity_registry.async_get(sensor_id).device_class is None
        await _save(hass, init_integration, force_binary_sensor=[TEMPERATURE_ID])
        assert hass.states.get(entity_id).attributes["device_class"] == "window"

    @pytest.mark.parametrize("failure", ["empty", "auth"])
    async def test_partial_answer(
        self,
        hass: HomeAssistant,
        box: FakeEedomusBox,
        init_integration: MockConfigEntry,
        failure: str,
    ) -> None:
        """Without the values, a binary sensor stays one."""
        box.fail(failure, "periph.value_list")
        await _reload(hass, init_integration)
        for periph_id in (DOOR_ID, CONTACT_ID):
            assert _domains(hass, init_integration, periph_id) == {"binary_sensor"}
        assert hass.states.get(f"binary_sensor.eedomus_{DOOR_ID}").state == "on"
        assert _domains(hass, init_integration, RELAY_ID) == {"sensor"}

        box.recover()
        await _reload(hass, init_integration)
        assert _domains(hass, init_integration, DOOR_ID) == {"binary_sensor"}
