"""Expose as binary sensors the sensors that only report off or on.

A door or window opening detector has a usage the mapping does not know: it
used to be a sensor showing 0 or 100. Its Z-Wave identity tells what it is:
a binary sensor (generic type 0x20, or command class 48), whose value list
holds exactly 0 and 100. The user can also force any sensor to be a binary
sensor, on whenever its value is not 0.

- `is_binary_detector` decides for one peripheral;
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

# GENERIC_TYPE_SENSOR_BINARY: the box gives the generic type in hexadecimal
_GENERIC_SENSOR_BINARY = "20"
# COMMAND_CLASS_SENSOR_BINARY
_SENSOR_BINARY = "48"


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


def has_off_on_values(periph: dict) -> bool:
    """Tell whether the value list of a peripheral holds exactly 0 and 100."""
    if normalize_value_type(periph.get("value_type")) not in LIST_TYPES:
        return False
    values = periph.get("values")
    if not isinstance(values, list) or len(values) != 2:
        return False
    numbers = {_number(v.get("value")) for v in values if isinstance(v, dict)}
    return numbers == {0, 100}


def is_binary_detector(periph: dict) -> bool:
    """Tell whether a peripheral is a Z-Wave binary sensor reporting 0 or 100."""
    generic = str(periph.get("GENERIC") or "").strip().upper()
    return has_off_on_values(periph) and (
        generic == _GENERIC_SENSOR_BINARY or _SENSOR_BINARY in _classes(periph)
    )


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
        elif is_binary_detector(periph):
            justification = "Z-Wave binary sensor whose values are 0 and 100"
        elif periph_id in registered:
            justification = "Stays a binary sensor: the box did not return everything"
        else:
            continue
        # The device class comes from the usage, or from the user
        periph.update(
            ha_entity="binary_sensor", ha_subtype="", justification=justification
        )
        periph[CHOSEN_KEY] = True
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
