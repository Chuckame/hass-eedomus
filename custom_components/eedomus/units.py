"""Units of the eedomus API, translated to those of Home Assistant."""

from __future__ import annotations

from typing import Any

from .value_resolver import normalize_unit

# Device class: units Home Assistant accepts for it. Home Assistant warns about
# any other combination.
CLASS_UNITS: dict[str, frozenset[str]] = {
    "temperature": frozenset({"°C", "°F", "K"}),
    "humidity": frozenset({"%"}),
    "moisture": frozenset({"%"}),
    "battery": frozenset({"%"}),
    "power": frozenset({"mW", "W", "kW", "MW"}),
    "energy": frozenset({"Wh", "kWh", "MWh"}),
    "apparent_power": frozenset({"VA", "kVA"}),
    "voltage": frozenset({"mV", "V", "kV"}),
    "current": frozenset({"mA", "A"}),
    "frequency": frozenset({"Hz", "kHz", "MHz", "GHz"}),
    "illuminance": frozenset({"lx"}),
    "pressure": frozenset({"Pa", "hPa", "kPa", "bar", "mbar", "mmHg", "psi"}),
    "atmospheric_pressure": frozenset({"Pa", "hPa", "kPa", "bar", "mbar", "mmHg"}),
    "carbon_dioxide": frozenset({"ppm"}),
    "carbon_monoxide": frozenset({"ppm"}),
    "volatile_organic_compounds": frozenset({"mg/m³", "\u03bcg/m³"}),
    "pm25": frozenset({"\u03bcg/m³"}),
    "pm10": frozenset({"\u03bcg/m³"}),
    "sound_pressure": frozenset({"dB", "dBA"}),
    "signal_strength": frozenset({"dB", "dBm"}),
    "wind_speed": frozenset({"km/h", "m/s", "kn", "mph"}),
    "speed": frozenset({"km/h", "m/s", "kn", "mph"}),
    "precipitation": frozenset({"mm", "cm"}),
    "precipitation_intensity": frozenset({"mm/h"}),
    "distance": frozenset({"mm", "cm", "m", "km"}),
    "water": frozenset({"L", "m³"}),
    "gas": frozenset({"L", "m³"}),
    "volume": frozenset({"mL", "L", "m³"}),
    "volume_flow_rate": frozenset({"m³/h", "L/h", "L/min"}),
    "duration": frozenset({"s", "min", "h", "d"}),
    "data_size": frozenset({"B", "kB", "MB", "GB", "TB"}),
}

# Device classes of the meters: Home Assistant refuses the measurement state
# class for them, they need a total, which the history import does not write
# (it imports means).
METER_CLASSES = frozenset({"energy", "gas", "water", "volume"})

# Subtypes of a mapping that do not bear the name of their device class
_SUBTYPE_CLASSES = {
    "co2": "carbon_dioxide",
    "co": "carbon_monoxide",
    "noise": "sound_pressure",
    "wind": "wind_speed",
    "rain": "precipitation",
}

# Device class of the units that can only mean one thing
_UNIT_CLASSES = {
    unit: device_class
    for device_class in (
        "temperature",
        "power",
        "energy",
        "apparent_power",
        "voltage",
        "current",
        "frequency",
        "illuminance",
        "pressure",
        "data_size",
    )
    for unit in CLASS_UNITS[device_class]
}

_KNOWN_UNITS = frozenset().union(*CLASS_UNITS.values())

# Other spellings of the units, in lower case
_UNIT_ALIASES = {
    # Right letters, wrong case; "mw" could be two units and is left alone
    **{unit.lower(): unit for unit in _KNOWN_UNITS - {"mW", "MW"}},
    "c": "°C",
    "degc": "°C",
    "f": "°F",
    "lux": "lx",
    "db(a)": "dBA",
    "mb": "mbar",
    "kmh": "km/h",
    "kph": "km/h",
    "m3": "m³",
    "m^3": "m³",
    "m3/h": "m³/h",
    "mg/m3": "mg/m³",
    # Home Assistant writes the Greek letter (U+03BC), not the micro sign (U+00B5)
    "\u00b5g/m3": "\u03bcg/m³",
    "\u00b5g/m³": "\u03bcg/m³",
    "\u03bcg/m3": "\u03bcg/m³",
    "ug/m3": "\u03bcg/m³",
    "sec": "s",
    "mn": "min",
    # Bytes ("octets") on a French box
    "o": "B",
    "ko": "kB",
    "mo": "MB",
    "go": "GB",
    "to": "TB",
}


def to_ha_unit(unit: Any) -> str | None:
    """Return the Home Assistant spelling of a unit, None when it is blank.

    An unknown unit is kept as is.
    """
    unit = normalize_unit(unit)
    if not unit or unit in _KNOWN_UNITS:
        return unit or None
    return _UNIT_ALIASES.get(unit.lower(), unit)


def sensor_state_class(device_class: str | None) -> str | None:
    """Return the state class of a numeric sensor.

    A measurement, so that the recorder compiles its long-term statistics,
    except for the meters (see METER_CLASSES), which keep none.
    """
    return None if device_class in METER_CLASSES else "measurement"


def sensor_class_and_unit(
    api_unit: Any,
    subtype: str | None,
    default_class: str | None,
    default_unit: str | None,
) -> tuple[str | None, str | None]:
    """Return the device class and the unit of a sensor.

    The unit of the box wins over the default one of the mapping. The device
    class follows it: the one of the mapping if it accepts this unit, else the
    one the unit implies, if any.
    """
    unit = to_ha_unit(api_unit)
    if unit is None:
        return default_class, default_unit
    wanted = default_class or _SUBTYPE_CLASSES.get(subtype, subtype)
    if wanted == "temperature" and unit == "°":
        unit = "°C"
    if unit in CLASS_UNITS.get(wanted, ()):
        return wanted, unit
    return _UNIT_CLASSES.get(unit), unit
