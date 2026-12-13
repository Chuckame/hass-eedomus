"""Home Assistant areas of the eedomus rooms.

The user may map an eedomus room to any Home Assistant area. A mapped room
always goes to its area; the others follow the create_areas option (the
area named after the room, created when missing, or none). Home Assistant
only applies an area when it creates a device; a new mapping moves the
devices still in the area the former one gave them.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr

from .const import CONF_CREATE_AREAS, CONF_ROOM_AREAS, DEFAULT_CREATE_AREAS, DOMAIN
from .entity import _get_config_value, device_periph_id
from .log import get_logger

_LOGGER = get_logger(__name__)


def room_of(periph: Mapping) -> tuple[str, str]:
    """Return the room id and the room name of a peripheral."""
    return (
        str(periph.get("room_id") or "").strip(),
        str(periph.get("room_name") or "").strip(),
    )


def box_rooms(peripherals: Iterable[Mapping]) -> dict[str, str]:
    """Return the named rooms of the box, {room_id: name}, sorted by name."""
    rooms = {}
    for periph in peripherals:
        room_id, name = room_of(periph)
        if room_id and name:
            rooms[room_id] = name
    return dict(sorted(rooms.items(), key=lambda item: (item[1].casefold(), item[0])))


def room_fields(rooms: Mapping[str, str]) -> dict[str, str]:
    """Return a unique form field per room, {field: room_id}.

    The frontend shows the name of a field without translation as it is:
    the field is the room name, followed by its id when two rooms share it.
    """
    names = [name for name in rooms.values()]
    return {
        (name if names.count(name) == 1 else f"{name} ({room_id})"): room_id
        for room_id, name in rooms.items()
    }


def room_areas(entry) -> dict[str, str]:
    """Return the mapping of the entry, {room_id: area_id}."""
    mapping = _get_config_value(entry, CONF_ROOM_AREAS, None)
    return dict(mapping) if isinstance(mapping, Mapping) else {}


def create_areas(entry) -> bool:
    """Return whether an unmapped room gives an area named after it."""
    return bool(_get_config_value(entry, CONF_CREATE_AREAS, DEFAULT_CREATE_AREAS))


def suggested_area(hass: HomeAssistant, entry, room_id: str, name: str) -> str | None:
    """Return the area name a new device of a room is placed in, if any."""
    if area_id := room_areas(entry).get(room_id):
        if area := ar.async_get(hass).async_get_area(area_id):
            return area.name
    if name and create_areas(entry):
        return name
    return None


def default_area_id(hass: HomeAssistant, entry, name: str) -> str | None:
    """Return the existing area an unmapped room gives, if any."""
    if not name or not create_areas(entry):
        return None
    area = ar.async_get(hass).async_get_area_by_name(name)
    return area.id if area else None


def target_area_id(
    hass: HomeAssistant, entry, mapping: Mapping[str, str], room_id: str, name: str
) -> str | None:
    """Return the existing area of a room under a mapping, if any."""
    area_id = mapping.get(room_id)
    if area_id and ar.async_get(hass).async_get_area(area_id):
        return area_id
    return default_area_id(hass, entry, name)


@callback
def async_move_devices(
    hass: HomeAssistant,
    entry,
    peripherals: Mapping[str, Mapping],
    new_mapping: Mapping[str, str],
) -> int:
    """Move the devices of the rooms whose area changed; return their count.

    A device moves only when it is still in the former area of its room, or
    in none: a device the user placed elsewhere stays where it is.
    """
    old_mapping = room_areas(entry)
    registry = dr.async_get(hass)
    prefix = f"{entry.entry_id}_"
    moved = 0
    for device in dr.async_entries_for_config_entry(registry, entry.entry_id):
        periph_ids = [
            identifier[len(prefix) :]
            for domain, identifier in device.identifiers
            if domain == DOMAIN and identifier.startswith(prefix)
        ]
        periph_id = next((p for p in periph_ids if p in peripherals), None)
        if periph_id is None:
            continue
        room_id, name = room_of(peripherals[device_periph_id(peripherals, periph_id)])
        if not room_id:
            continue
        old = target_area_id(hass, entry, old_mapping, room_id, name)
        new = target_area_id(hass, entry, new_mapping, room_id, name)
        if new is None or new == old or device.area_id not in (None, old):
            continue
        registry.async_update_device(device.id, area_id=new)
        moved += 1
    if moved:
        _LOGGER.info("Moved %d device(s) to the area of their eedomus room", moved)
    return moved
