"""Last contact of the devices, and those silent for too long.

The eedomus API does not give the last radio communication of a module, only
the date of the last value of each peripheral. The last contact is the most
recent sign of life known: the latest of these dates among all the peripherals
of the module, or the latest call of the box to the webhook. The module may
have communicated since then without any new value.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from homeassistant.util import dt as dt_util

from .const import (
    CONF_UNAVAILABLE_AFTER_BATTERY,
    CONF_UNAVAILABLE_AFTER_MAINS,
    DEFAULT_UNAVAILABLE_AFTER,
)
from .entity import _get_config_value, device_periph_id
from .value_resolver import is_unreachable

BATTERY = "battery"
MAINS = "mains"

# Set on a peripheral by a call to the webhook, even with an unchanged value
LAST_PUSH = "last_push"

_TIMEOUT_OPTIONS = {
    BATTERY: CONF_UNAVAILABLE_AFTER_BATTERY,
    MAINS: CONF_UNAVAILABLE_AFTER_MAINS,
}
_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"
_ZWAVE_BATTERY_CLASS = "128"
_ZIGBEE_BATTERY_SOURCE = "3"


def box_now() -> str:
    """Return the current date like the box writes them: in local time."""
    return dt_util.now().strftime(_DATE_FORMAT)


def _parse_date(value) -> datetime | None:
    """Return a date of the box, None if it has no valid one."""
    try:
        date = datetime.strptime(str(value or "")[:19], _DATE_FORMAT)
    except ValueError:
        return None
    return date.replace(tzinfo=dt_util.get_default_time_zone())


def _module_peripherals(coordinator, periph_id: str) -> list[dict]:
    """Return the peripherals of the module of a peripheral, itself included.

    The ignored ones too: they are out of Home Assistant, but still a sign of
    life of the module.
    """
    data = {**coordinator.ignored_data, **(coordinator.data or {})}
    module_id = device_periph_id(data, periph_id)
    return [
        periph
        for member_id, periph in data.items()
        if member_id == module_id or periph.get("parent_periph_id") == module_id
    ]


def _text(periph: dict, key: str) -> str:
    """Return a field of a peripheral as text, empty if it has none."""
    return str(periph.get(key) or "").strip()


def _on_battery(periph: dict) -> bool:
    """Whether a peripheral says that its module runs on batteries."""
    # "48,132" or, with the versions of the classes, "94:2,133:2"
    classes = _text(periph, "SUPPORTED_CLASSES").split(",")
    return (
        _text(periph, "battery") != ""
        or _text(periph, "power_source") == _ZIGBEE_BATTERY_SOURCE
        or _ZWAVE_BATTERY_CLASS in (item.split(":")[0].strip() for item in classes)
    )


def _on_radio(periph: dict) -> bool:
    """Whether a peripheral is the one of a Z-Wave or Zigbee module."""
    return _text(periph, "NODE") not in ("", "0") or _text(periph, "ext_addr") != ""


def power_source(coordinator, periph_id: str) -> str | None:
    """Return what powers the module of a peripheral.

    None when it is not known to be a module: a virtual peripheral, a script,
    a program... has nothing to be in contact with.
    """
    module = _module_peripherals(coordinator, periph_id)
    if any(map(_on_battery, module)):
        return BATTERY
    if any(map(_on_radio, module)):
        return MAINS
    return None


def last_contact(coordinator, periph_id: str) -> datetime | None:
    """Return the last contact of the module of a peripheral, None if unknown."""
    dates = [
        date
        for periph in _module_peripherals(coordinator, periph_id)
        # The box dates the loss of a peripheral too: not a sign of life
        if not is_unreachable(periph)
        for key in ("last_value_change", LAST_PUSH)
        if (date := _parse_date(periph.get(key)))
    ]
    return max(dates, default=None)


def is_silent(coordinator, periph_id: str) -> bool:
    """Whether the module of a peripheral has been silent for too long."""
    entry = coordinator.config_entry
    hours = {
        source: _get_config_value(entry, option, DEFAULT_UNAVAILABLE_AFTER)
        for source, option in _TIMEOUT_OPTIONS.items()
    }
    if not any(hours.values()):
        return False
    timeout = hours.get(power_source(coordinator, periph_id))
    if not timeout:
        return False
    contact = last_contact(coordinator, periph_id)
    return contact is not None and dt_util.utcnow() - contact > timedelta(hours=timeout)
