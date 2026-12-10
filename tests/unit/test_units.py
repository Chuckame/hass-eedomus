"""Units and device classes of the sensors."""

import pytest

from custom_components.eedomus.sensor import SUBTYPE_DEFAULTS
from custom_components.eedomus.units import sensor_class_and_unit, to_ha_unit

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("api_unit", "expected"),
    [
        (None, None),
        ("", None),
        (" ", None),
        ("Lux", "lx"),
        ("lx", "lx"),
        ("°", "°"),
        ("°C", "°C"),
        ("W", "W"),
        ("w", "W"),
        ("kWh", "kWh"),
        ("KWH", "kWh"),
        ("ppm", "ppm"),
        ("dB", "dB"),
        ("hPa", "hPa"),
        ("mbar", "mbar"),
        ("%", "%"),
        (" km/h ", "km/h"),
        ("Km/h", "km/h"),
        ("m3", "m³"),
        ("µg/m3", "μg/m³"),
        ("Ko", "kB"),
        # Case makes a difference
        ("mW", "mW"),
        ("MW", "MW"),
        ("MB", "MB"),
        # Unknown: kept as is
        ("UV index", "UV index"),
    ],
)
def test_to_ha_unit(api_unit, expected):
    assert to_ha_unit(api_unit) == expected


@pytest.mark.parametrize(
    ("subtype", "api_unit", "expected"),
    [
        # Nothing from the box: the defaults of the mapping
        ("temperature", "", ("temperature", "°C")),
        ("energy", " ", ("energy", "Wh")),
        ("time", None, (None, "h")),
        ("cpu", "", ("cpu", "%")),
        ("illuminance", "", (None, None)),
        (None, "", (None, None)),
        # The unit of the box wins, and the device class follows
        ("energy", "W", ("power", "W")),
        ("energy", "kWh", ("energy", "kWh")),
        ("power", "Wh", ("energy", "Wh")),
        ("temperature", "%", (None, "%")),
        ("temperature", "°F", ("temperature", "°F")),
        ("temperature", "°", ("temperature", "°C")),
        ("time", "min", (None, "min")),
        ("cpu", "%", (None, "%")),
        ("disk_free_space", "Ko", ("data_size", "kB")),
        # Subtypes without defaults
        ("illuminance", "Lux", ("illuminance", "lx")),
        ("moisture", "%", ("moisture", "%")),
        ("pressure", "mbar", ("pressure", "mbar")),
        ("co2", "ppm", ("carbon_dioxide", "ppm")),
        ("noise", "dB", ("sound_pressure", "dB")),
        ("wind_speed", "km/h", ("wind_speed", "km/h")),
        # No subtype: a device class when the unit leaves no doubt
        (None, "W", ("power", "W")),
        ("unknown", "V", ("voltage", "V")),
        (None, "%", (None, "%")),
        (None, "ppm", (None, "ppm")),
        (None, "°", (None, "°")),
        (None, "m3", (None, "m³")),
        (None, "bananas", (None, "bananas")),
    ],
)
def test_sensor_class_and_unit(subtype, api_unit, expected):
    defaults = SUBTYPE_DEFAULTS.get(subtype, (None, None))
    assert sensor_class_and_unit(api_unit, subtype, *defaults) == expected
