"""Devices, units and battery sensors from the metadata the box returns."""

from __future__ import annotations

from pathlib import Path

import pytest
from homeassistant.components.sensor.const import (
    DEVICE_CLASS_STATE_CLASSES,
    DEVICE_CLASS_UNITS,
    SensorDeviceClass,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.eedomus import module_models, units
from custom_components.eedomus.const import DOMAIN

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

ZIGBEE_ID = "1000020"
METER_ID = "1000021"
LUX_ID = "1000022"
# A multi-sensor whose ids are out of order: the parent has the highest one,
# and the first child (in numeric order) the shortest
SENSOR_PARENT_ID = "1000040"
SENSOR_CHILD_1_ID = "999999"
SENSOR_CHILD_2_ID = "1000030"

FIBARO = ("Fibargroup", "FGS-221 (Double Relay Switch 2x1.5kW)")
FIBARO_IDS = {
    "MANUFACTURER_ID": "271",
    "PRODUCT_TYPE_ID": "512",
    "PRODUCT_ID": "4106",
}

# What Home Assistant logs about a sensor or a device that is not right
WARNINGS = (
    "is not a valid unit for the device class",
    "is using state class",
    "Detected that custom integration",
)


@pytest.fixture(autouse=True)
def no_home_assistant_warning(caplog: pytest.LogCaptureFixture):
    """Fail when Home Assistant reports a misuse of its API."""
    yield
    for when in ("setup", "call"):
        for record in caplog.get_records(when):
            message = record.getMessage()
            assert not any(warning in message for warning in WARNINGS), message


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Set the config entry up and wait for its entities."""
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED


def _state(hass: HomeAssistant, entry: MockConfigEntry, key: str) -> State:
    """Return the state of a sensor from its unique_id."""
    entity_id = er.async_get(hass).async_get_entity_id(
        "sensor", DOMAIN, f"{entry.entry_id}_{key}"
    )
    return hass.states.get(entity_id)


def _device(
    hass: HomeAssistant, entry: MockConfigEntry, periph_id: str
) -> dr.DeviceEntry:
    """Return the device of any entity of a peripheral."""
    unique_id = f"{entry.entry_id}_{periph_id}"
    for entity in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id):
        if entity.unique_id in (unique_id, f"{unique_id}_select"):
            return dr.async_get(hass).async_get(entity.device_id)
    raise AssertionError(f"no entity for {periph_id}")


def _battery_ids(hass: HomeAssistant, entry: MockConfigEntry) -> set[str]:
    """Return the peripherals whose battery sensor is registered."""
    return {
        entity.unique_id.removeprefix(f"{entry.entry_id}_").removesuffix("_battery")
        for entity in er.async_entries_for_config_entry(
            er.async_get(hass), entry.entry_id
        )
        if entity.unique_id.endswith("_battery")
    }


def _register_battery(hass: HomeAssistant, entry: MockConfigEntry, periph_id: str):
    """Register a battery sensor as a former release did."""
    er.async_get(hass).async_get_or_create(
        "sensor",
        DOMAIN,
        f"{entry.entry_id}_{periph_id}_battery",
        config_entry=entry,
    )


def _add_multi_sensor(
    box: FakeEedomusBox, parent: str = "", child_1: str = "", child_2: str = ""
) -> None:
    """Add a multi-sensor, with the battery level of each channel."""
    box.add(SENSOR_PARENT_ID, "Attic sensor", "37", battery=parent)
    for periph_id, battery in (
        (SENSOR_CHILD_1_ID, child_1),
        (SENSOR_CHILD_2_ID, child_2),
    ):
        box.add(
            periph_id,
            f"Attic sensor {periph_id}",
            "7",
            parent_periph_id=SENSOR_PARENT_ID,
            unit="°C",
            last_value="18",
            battery=battery,
        )


# --- Area ----------------------------------------------------------------------


async def test_areas(
    hass: HomeAssistant,
    box: FakeEedomusBox,
    config_entry: MockConfigEntry,
    area_registry: ar.AreaRegistry,
) -> None:
    """A new device goes to the room of its peripheral, the parent if any."""
    box.update(MULTI_CHILD_1_ID, room_name="Kitchen")
    box.update(TEMPERATURE_ID, room_name=" ")
    await _setup(hass, config_entry)

    def area(periph_id: str) -> str | None:
        area_id = _device(hass, config_entry, periph_id).area_id
        return area_registry.async_get_area(area_id).name if area_id else None

    assert area(RELAY_ID) == "Hallway"
    assert area(MULTI_CHILD_1_ID) == "Garage"
    assert area(SELECT_ID) == "Living room"
    assert area(TEMPERATURE_ID) is None
    assert "Kitchen" not in {area.name for area in area_registry.async_list_areas()}


async def test_area_of_an_existing_device(
    hass: HomeAssistant,
    box: FakeEedomusBox,
    config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
) -> None:
    """The user's choice wins: the room is not applied to a known device."""
    await _setup(hass, config_entry)
    device = _device(hass, config_entry, RELAY_ID)
    device_registry.async_update_device(device.id, area_id=None)

    await hass.config_entries.async_reload(config_entry.entry_id)
    await hass.async_block_till_done()

    assert _device(hass, config_entry, RELAY_ID).area_id is None


@pytest.mark.parametrize("entry_options", [{"create_areas": False}])
async def test_areas_turned_off(
    hass: HomeAssistant,
    box: FakeEedomusBox,
    config_entry: MockConfigEntry,
    area_registry: ar.AreaRegistry,
) -> None:
    """Without the option, no device gets an area and no area is created."""
    await _setup(hass, config_entry)

    assert _device(hass, config_entry, RELAY_ID).area_id is None
    assert _device(hass, config_entry, SELECT_ID).area_id is None
    assert not list(area_registry.async_list_areas())


async def test_areas_turned_off_later(
    hass: HomeAssistant,
    box: FakeEedomusBox,
    config_entry: MockConfigEntry,
    area_registry: ar.AreaRegistry,
) -> None:
    """Turning the option off spares the areas already given."""
    await _setup(hass, config_entry)
    box.add(
        ZIGBEE_ID,
        "Bedroom humidity",
        "22",
        unit="%",
        last_value="45",
        room_name="Bedroom",
    )

    hass.config_entries.async_update_entry(
        config_entry, options={**config_entry.options, "create_areas": False}
    )
    await hass.config_entries.async_reload(config_entry.entry_id)
    await hass.async_block_till_done()

    hallway = _device(hass, config_entry, RELAY_ID).area_id
    assert area_registry.async_get_area(hallway).name == "Hallway"
    assert _device(hass, config_entry, ZIGBEE_ID).area_id is None
    assert "Bedroom" not in {area.name for area in area_registry.async_list_areas()}


# --- Manufacturer and model ----------------------------------------------------


async def test_manufacturer_and_model(
    hass: HomeAssistant, box: FakeEedomusBox, config_entry: MockConfigEntry
) -> None:
    """The module is named from its identifiers."""
    box.add(
        ZIGBEE_ID,
        "Bedroom humidity",
        "22",
        unit="%",
        last_value="45",
        manufacturer_name="Fake Zigbee",
        model_identifier="FZ-1",
    )
    # Only the children of this one bear the identifiers
    _add_multi_sensor(box)
    box.update(SENSOR_CHILD_2_ID, **FIBARO_IDS)
    await _setup(hass, config_entry)

    def module(periph_id: str) -> tuple[str | None, str | None]:
        device = _device(hass, config_entry, periph_id)
        return device.manufacturer, device.model

    assert module(MULTI_PARENT_ID) == FIBARO
    assert module(MULTI_CHILD_1_ID) == FIBARO
    assert (
        _device(hass, config_entry, MULTI_CHILD_2_ID).id
        == _device(hass, config_entry, MULTI_PARENT_ID).id
    )
    assert module(ZIGBEE_ID) == ("Fake Zigbee", "FZ-1")
    assert module(SENSOR_PARENT_ID) == FIBARO
    assert module(SENSOR_CHILD_1_ID) == FIBARO
    # Module missing from the table, then peripherals without identifiers
    assert module(RELAY_ID) == (None, None)
    assert module(TEMPERATURE_ID) == (None, None)
    assert module(SELECT_ID) == (None, None)


async def test_former_manufacturer_and_model_are_cleared(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    device_registry: dr.DeviceRegistry,
) -> None:
    """The constant values of the former releases do not linger."""
    device_registry.async_get_or_create(
        config_entry_id=config_entry.entry_id,
        identifiers={(DOMAIN, f"{config_entry.entry_id}_{TEMPERATURE_ID}")},
        manufacturer="Eedomus",
        model="Température [ambiante]",
    )
    await _setup(hass, config_entry)

    device = _device(hass, config_entry, TEMPERATURE_ID)
    assert (device.manufacturer, device.model) == (None, None)


async def test_missing_zwave_table(
    hass: HomeAssistant,
    config_entry: MockConfigEntry,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Without the table, the modules are just not named."""
    monkeypatch.setattr(module_models, "_zwave_models", None)
    monkeypatch.setattr(module_models, "_ZWAVE_MODELS_FILE", tmp_path / "missing.json")
    await _setup(hass, config_entry)

    assert "Z-Wave modules will not be named" in caplog.text
    device = _device(hass, config_entry, MULTI_PARENT_ID)
    assert (device.manufacturer, device.model) == (None, None)


# --- Units ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("usage_id", "unit", "expected"),
    [
        # Usage 26, which the mapping presents as an energy in Wh
        ("26", "W", ("power", "W", "measurement")),
        ("26", "kWh", ("energy", "kWh", None)),
        ("26", "", ("energy", "Wh", None)),
        ("26", " ", ("energy", "Wh", None)),
        ("7", "°C", ("temperature", "°C", "measurement")),
        ("24", "Lux", ("illuminance", "lx", "measurement")),
        ("24", "", (None, None, "measurement")),
        ("22", "%", ("moisture", "%", "measurement")),
        ("23", "%", (None, "%", "measurement")),
        # Usages without any mapping
        ("9990", "ppm", (None, "ppm", "measurement")),
        ("9990", "dB", (None, "dB", "measurement")),
        ("9990", "hPa", ("pressure", "hPa", "measurement")),
        ("9990", "km/h", (None, "km/h", "measurement")),
        ("9990", "m3", (None, "m³", "measurement")),
        ("9990", "°", (None, "°", "measurement")),
        # A text has no unit
        ("35", "°", (None, None, None)),
    ],
)
async def test_units(
    hass: HomeAssistant,
    box: FakeEedomusBox,
    config_entry: MockConfigEntry,
    usage_id: str,
    unit: str,
    expected: tuple[str | None, str | None, str | None],
) -> None:
    """The unit of the box is used, with a device class that accepts it.

    A number is a measurement, for its long-term statistics; a text and a
    meter are not.
    """
    box.add(METER_ID, "Some sensor", usage_id, unit=unit, last_value="12.5")
    await _setup(hass, config_entry)

    state = _state(hass, config_entry, METER_ID)
    assert state.state == "12.5"
    assert (
        state.attributes.get("device_class"),
        state.attributes.get("unit_of_measurement"),
        state.attributes.get("state_class"),
    ) == expected


async def test_unit_of_a_child_meter(
    hass: HomeAssistant, box: FakeEedomusBox, config_entry: MockConfigEntry
) -> None:
    """A power meter that is a channel of a module is in W as well."""
    box.add(
        METER_ID,
        "Double relay power",
        "26",
        parent_periph_id=MULTI_PARENT_ID,
        unit="W",
        last_value="60",
    )
    await _setup(hass, config_entry)

    state = _state(hass, config_entry, METER_ID)
    assert state.attributes["device_class"] == "power"
    assert state.attributes["unit_of_measurement"] == "W"


def test_device_classes_accept_their_units() -> None:
    """Home Assistant knows the device classes and accepts their units."""
    for device_class, class_units in units.CLASS_UNITS.items():
        assert class_units <= DEVICE_CLASS_UNITS[SensorDeviceClass(device_class)]


def test_device_classes_accept_their_state_class() -> None:
    """Home Assistant accepts the state class of each device class."""
    for device_class in units.CLASS_UNITS:
        allowed = DEVICE_CLASS_STATE_CLASSES[SensorDeviceClass(device_class)]
        state_class = units.sensor_state_class(device_class)
        if state_class is None:
            # Only a meter goes without, as a measurement is refused for it
            assert device_class in units.METER_CLASSES
            assert SensorStateClass.MEASUREMENT not in allowed
        else:
            assert SensorStateClass(state_class) in allowed


# --- Battery -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("batteries", "kept", "level", "silent"),
    [
        (("90", "80", "70"), SENSOR_PARENT_ID, "90", set()),
        (("0", "80", "70"), SENSOR_PARENT_ID, "0", set()),
        (("", "80", "70"), SENSOR_CHILD_1_ID, "80", {SENSOR_PARENT_ID}),
        # Not levels
        (
            (" ", "255", "70"),
            SENSOR_CHILD_2_ID,
            "70",
            {SENSOR_PARENT_ID, SENSOR_CHILD_1_ID},
        ),
        (
            ("low", "", "70"),
            SENSOR_CHILD_2_ID,
            "70",
            {SENSOR_PARENT_ID, SENSOR_CHILD_1_ID},
        ),
    ],
)
async def test_one_battery_per_device(
    hass: HomeAssistant,
    box: FakeEedomusBox,
    config_entry: MockConfigEntry,
    batteries: tuple[str, str, str],
    kept: str,
    level: str,
    silent: set[str],
) -> None:
    """A device has one battery sensor; those it had in excess are removed.

    Except those without a level, which may well have one again later.
    """
    _add_multi_sensor(box, *batteries)
    for periph_id in (SENSOR_PARENT_ID, SENSOR_CHILD_1_ID, SENSOR_CHILD_2_ID):
        _register_battery(hass, config_entry, periph_id)
    await _setup(hass, config_entry)

    assert _battery_ids(hass, config_entry) == {kept, BATTERY_ID} | silent
    assert _state(hass, config_entry, f"{kept}_battery").state == level
    entity = er.async_get(hass).async_get(
        _state(hass, config_entry, f"{kept}_battery").entity_id
    )
    device = _device(hass, config_entry, SENSOR_PARENT_ID)
    assert entity.device_id == device.id


async def test_parent_silent_during_a_setup(
    hass: HomeAssistant, box: FakeEedomusBox, config_entry: MockConfigEntry
) -> None:
    """A parent without a level at startup keeps its battery sensor."""
    _add_multi_sensor(box, "90", "80", "70")
    await _setup(hass, config_entry)
    entity_id = _state(hass, config_entry, f"{SENSOR_PARENT_ID}_battery").entity_id
    er.async_get(hass).async_update_entity(entity_id, name="Mine")

    box.update(SENSOR_PARENT_ID, battery="")
    assert await hass.config_entries.async_reload(config_entry.entry_id)
    await hass.async_block_till_done()
    assert _battery_ids(hass, config_entry) == {
        SENSOR_PARENT_ID,
        SENSOR_CHILD_1_ID,
        BATTERY_ID,
    }

    box.update(SENSOR_PARENT_ID, battery="90")
    assert await hass.config_entries.async_reload(config_entry.entry_id)
    await hass.async_block_till_done()
    assert _battery_ids(hass, config_entry) == {SENSOR_PARENT_ID, BATTERY_ID}
    assert er.async_get(hass).async_get(entity_id).name == "Mine"
    assert hass.states.get(entity_id).state == "90"


async def test_battery_sensors_are_kept_without_a_replacement(
    hass: HomeAssistant, box: FakeEedomusBox, config_entry: MockConfigEntry
) -> None:
    """Nothing is removed from a device that reports no battery level."""
    _add_multi_sensor(box)
    _register_battery(hass, config_entry, SENSOR_CHILD_1_ID)
    _register_battery(hass, config_entry, SENSOR_CHILD_2_ID)
    await _setup(hass, config_entry)

    assert _battery_ids(hass, config_entry) == {
        SENSOR_CHILD_1_ID,
        SENSOR_CHILD_2_ID,
        BATTERY_ID,
    }


async def test_battery_of_children_without_their_parent(
    hass: HomeAssistant, box: FakeEedomusBox, config_entry: MockConfigEntry
) -> None:
    """Children whose parent is missing are devices of their own."""
    _add_multi_sensor(box, "90", "80", "70")
    box.remove(SENSOR_PARENT_ID)
    await _setup(hass, config_entry)

    assert _battery_ids(hass, config_entry) == {
        SENSOR_CHILD_1_ID,
        SENSOR_CHILD_2_ID,
        BATTERY_ID,
    }


async def test_battery_level_lost_and_found(
    hass: HomeAssistant, box: FakeEedomusBox, init_integration, full_refresh
) -> None:
    """The sensor is unavailable while the box gives no level."""
    for battery, state in (("", "unavailable"), ("x", "unavailable"), ("55", "55")):
        box.update(BATTERY_ID, battery=battery)
        await full_refresh()
        assert _state(hass, init_integration, f"{BATTERY_ID}_battery").state == state
