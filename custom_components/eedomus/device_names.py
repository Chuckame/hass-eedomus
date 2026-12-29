"""Keep the device names in sync with the box.

Home Assistant only reads the name of a device when its entities are added.
The name the user may have given (name_by_user) is kept apart: it stays, and
resetting it brings the name of the box back.
"""

from __future__ import annotations

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr

from .entity import device_name
from .entity_ids import device_periph_id
from .log import get_logger

_LOGGER = get_logger(__name__)


@callback
def async_sync_device_names(hass: HomeAssistant, entry, coordinator) -> None:
    """Rename the devices whose peripheral was renamed on the box."""
    data = coordinator.data or {}
    registry = dr.async_get(hass)
    for device in dr.async_entries_for_config_entry(registry, entry.entry_id):
        periph_id = device_periph_id(device, entry.entry_id)
        if periph_id not in data:
            continue
        name = device_name(data, periph_id)
        if name != device.name:
            _LOGGER.info("Device %s renamed on the box: %s", device.name, name)
            registry.async_update_device(device.id, name=name)
