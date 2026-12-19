"""Expose as binary sensors the sensors that only report off or on.

A door or window opening detector has a usage the mapping does not know: it
used to be a sensor showing 0 or 100. Its Z-Wave identity tells what it is:
a binary sensor (generic type 0x20, or command class 48) or a notification
sensor (generic type 0x07), whose value list holds 0 and 100. The user can
also force any sensor to be a binary sensor, on whenever its value is not 0.

The value list may hold other values, such as 50 for a vibration or 60 for a
tilt: these are events, which tell nothing about being open or closed. The
user may also have deleted it on the box: the Z-Wave identity is then enough.

- `is_binary_detector` decides for one peripheral;
- `is_event` tells the events from the states;
- `apply_binary_sensors` applies it once, right after the mapping;
- `async_move_entities` brings the entity registry in line at setup.
"""

from __future__ import annotations

from homeassistant.core import callback

from .const import CONF_FORCE_BINARY_SENSOR, DOMAIN
from .entity import MAPPED_BY_USER, _get_config_value
from .entity_ids import async_move_entity
from .log import get_logger
from .mapping_registry import register_device_mapping
from .value_resolver import LIST_TYPES, normalize_value_type

_LOGGER = get_logger(__name__)

# Set on the peripherals made binary sensors here
CHOSEN_KEY = "binary_sensor_chosen"
# Set on those of them that are detectors, not merely forced by the user
DETECTOR_KEY = "binary_sensor_detector"

# GENERIC_TYPE_SENSOR_BINARY and GENERIC_TYPE_SENSOR_NOTIFICATION: the box
# gives the generic type in hexadecimal
_GENERIC_DETECTORS = ("20", "7", "07")
# COMMAND_CLASS_SENSOR_BINARY
_SENSOR_BINARY = "48"

_OFF_ON = {0, 100}


def _classes(periph: dict) -> set[str]:
    """Return the Z-Wave command classes of a peripheral."""
    # "114,134,48" or "94:2,48:1" (class:version)
    return {
        item.split(":")[0].strip()
        for item in str(periph.get("SUPPORTED_CLASSES") or "").split(",")
    }


def _number(value) -> float | None:
    """Return a value as a number, None if it is not one."""
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _listed_values(periph: dict) -> set[float | None]:
    """Return the numbers in the value list of a peripheral."""
    if normalize_value_type(periph.get("value_type")) not in LIST_TYPES:
        return set()
    values = periph.get("values")
    if not isinstance(values, list):
        return set()
    return {_number(v.get("value")) for v in values if isinstance(v, dict)}


def _has_empty_list(periph: dict) -> bool:
    """Tell whether a peripheral has a value list, without any value in it."""
    return normalize_value_type(
        periph.get("value_type")
    ) in LIST_TYPES and not periph.get("values")


def is_binary_detector(periph: dict) -> bool:
    """Tell whether a peripheral is a Z-Wave detector reporting 0 or 100."""
    listed = _listed_values(periph)
    if not _OFF_ON <= listed and not _has_empty_list(periph):
        return False
    generic = str(periph.get("GENERIC") or "").strip().upper()
    if generic in _GENERIC_DETECTORS:
        return True
    # Other modules support class 48 too: their other values may be levels
    return _SENSOR_BINARY in _classes(periph) and (not generic or listed == _OFF_ON)


def is_event(periph: dict) -> bool:
    """Tell whether the value of a binary sensor is an event, not a state.

    A vibration (50) says neither that a door is open nor that someone moves.
    Only for the opening and motion detectors: for the others, such as smoke
    detectors, any value but 0 is worth an alert.
    """
    if not periph.get(DETECTOR_KEY) and periph.get("ha_subtype") != "motion":
        return False
    value = _number(periph.get("last_value"))
    if value is None or value in _OFF_ON:
        return False
    # Even a value that is not listed: the box can hide some. A list without
    # 0 and 100 has its own meaning of on.
    return not periph.get("values") or _OFF_ON <= _listed_values(periph)


def choices(data: dict[str, dict]) -> dict[str, dict]:
    """Return the peripherals that can be forced to a binary sensor."""
    return {
        periph_id: periph
        for periph_id, periph in data.items()
        if isinstance(periph, dict)
        and (periph.get("ha_entity") == "sensor" or periph.get(CHOSEN_KEY))
    }


def apply_binary_sensors(hass, entry, data: dict[str, dict], complete: bool) -> None:
    """Make binary sensors of the sensors detected or forced as such.

    Only the sensors are concerned, and those the user mapped explicitly
    only when forced. `complete` is False when the box left a request
    unanswered: a sensor registered as a binary sensor then stays one.
    """
    forced = set()
    if entry is not None:
        forced = set(_get_config_value(entry, CONF_FORCE_BINARY_SENSOR, ()))
    for periph_id in sorted(forced):
        domain = data.get(periph_id, {}).get("ha_entity")
        if domain not in ("sensor", "binary_sensor"):
            _LOGGER.warning(
                "Peripheral %s cannot be forced to a binary sensor: it is %s",
                periph_id,
                f"mapped to {domain}" if domain else "not returned by the box",
            )
    registered = set() if complete else _registered_binary_sensors(hass, entry, data)
    for periph_id, periph in data.items():
        if periph.get("ha_entity") != "sensor":
            continue
        if periph_id in forced:
            justification = "Exposed as a binary sensor by the integration options"
        elif periph.get(MAPPED_BY_USER):
            continue
        elif is_binary_detector(periph) and (complete or periph.get("values")):
            justification = "Z-Wave detector whose values are 0 and 100"
        elif periph_id in registered:
            justification = "Stays a binary sensor: the box did not return everything"
        else:
            continue
        # The device class comes from the usage, or from the user
        periph.update(
            ha_entity="binary_sensor", ha_subtype="", justification=justification
        )
        periph[CHOSEN_KEY] = True
        periph[DETECTOR_KEY] = periph_id not in forced or is_binary_detector(periph)
        register_device_mapping(
            periph,
            periph.get("name", ""),
            periph_id,
            periph,
            entry.entry_id if entry is not None else None,
        )


def _registered_binary_sensors(hass, entry, data: dict[str, dict]) -> set[str]:
    """Return the peripherals registered as a binary sensor, not as a sensor."""
    if entry is None:
        return set()
    from homeassistant.helpers import entity_registry as er

    registry = er.async_get(hass)
    registered = set()
    for periph_id in data:
        unique_id = f"{entry.entry_id}_{periph_id}"
        if registry.async_get_entity_id(
            "binary_sensor", DOMAIN, unique_id
        ) and not registry.async_get_entity_id("sensor", DOMAIN, unique_id):
            registered.add(periph_id)
    return registered


@callback
def async_move_entities(hass, entry, data: dict[str, dict]) -> None:
    """Move the entities of the peripherals that went from sensor to binary sensor.

    Or back. To be called before the platforms are set up, so that they find
    the entity already registered in its new domain.
    """
    for periph_id, periph in data.items():
        domain = periph.get("ha_entity")
        if domain not in ("sensor", "binary_sensor"):
            continue
        former_domain = "sensor" if domain == "binary_sensor" else "binary_sensor"
        async_move_entity(
            hass, entry, f"{entry.entry_id}_{periph_id}", former_domain, domain
        )
