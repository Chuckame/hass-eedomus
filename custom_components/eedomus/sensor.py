"""Sensor entity for eedomus integration."""

from __future__ import annotations

from datetime import datetime

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity import DeviceInfo

from .const import COORDINATOR, DOMAIN, SENSOR_DEVICE_CLASSES
from .entity import (
    EedomusEntity,
    device_periph_id,
    map_device_to_ha_entity,
    periph_id_sort_key,
)
from .last_contact import last_contact, power_source
from .log import get_logger
from .text_sensor import EedomusTextSensor
from .units import sensor_class_and_unit, sensor_state_class
from .value_resolver import has_no_value, is_unreachable, resolve_display_value

_LOGGER = get_logger(__name__)

# Device class and unit of the subtypes, when the box reports no unit
SUBTYPE_DEFAULTS = {
    "temperature": ("temperature", "°C"),
    "humidity": ("humidity", "%"),
    "energy": ("energy", "Wh"),
    "power": ("power", "W"),
    "time": (None, "h"),
    "cpu_usage": ("cpu", "%"),
    "cpu": ("cpu", "%"),
    "disk_free_space": ("data_size", "B"),
}


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities
):
    """Set up eedomus sensor entities from config entry."""
    # Check if coordinator exists in the new structure
    if DOMAIN in hass.data and entry.entry_id in hass.data[DOMAIN]:
        entry_data = hass.data[DOMAIN][entry.entry_id]
        coordinator = entry_data.get(COORDINATOR) if COORDINATOR in entry_data else None
    else:
        coordinator = None

    if coordinator is None:
        _LOGGER.error("Coordinator not found for entry %s", entry.entry_id)
        return False

    entities = []

    # Get all peripherals and build parent-to-children mapping similar to light.py
    all_peripherals = coordinator.get_all_peripherals()
    parent_to_children = {}

    for periph_id, periph in all_peripherals.items():
        if periph.get("parent_periph_id"):
            parent_id = periph["parent_periph_id"]
            if parent_id not in parent_to_children:
                parent_to_children[parent_id] = []
            parent_to_children[parent_id].append(periph)

    # Handle parent-child relationships for sensors similar to light.py
    for periph_id, periph in all_peripherals.items():
        ha_entity = None
        if "ha_entity" in coordinator.data[periph_id]:
            ha_entity = coordinator.data[periph_id]["ha_entity"]

        parent_id = periph.get("parent_periph_id", None)
        if parent_id:
            # Children are managed by parent... similar to light logic
            eedomus_mapping = None
            if periph.get("usage_id") == "26":  # Energy meter like in light.py
                # Create energy sensor for consumption monitoring
                eedomus_mapping = {
                    "ha_entity": "sensor",
                    "ha_subtype": "energy",
                    "justification": "Energy consumption meter (usage_id=26)",
                }
            # Removed usage_id=82 mapping as it's now handled by the main mapping system as "select"
            if not eedomus_mapping is None:
                coordinator.data[periph_id].update(eedomus_mapping)
                _LOGGER.debug(
                    "Created energy sensor for %s (%s) - consumption monitoring",
                    periph["name"],
                    periph_id,
                )

    # Create sensor entities
    for periph_id, periph in all_peripherals.items():
        ha_entity = None
        if "ha_entity" in coordinator.data[periph_id]:
            ha_entity = coordinator.data[periph_id]["ha_entity"]

        # "text_sensor" is offered by the rules panel but has no platform of
        # its own: it is served here as a text sensor.
        if ha_entity not in ("sensor", "text_sensor"):
            continue

        _LOGGER.debug(
            "Creating sensor entity for %s (periph_id=%s) mapping=%s",
            periph["name"],
            periph_id,
            coordinator.data[periph_id],
        )

        # Check if this is a text sensor with dynamic value mapping
        entity_specifics = coordinator.data[periph_id].get("entity_specifics", {})
        if entity_specifics.get("value_mapping") == "dynamic_from_values":
            _LOGGER.info(
                "🆕 Creating dynamic text sensor for %s (%s)", periph["name"], periph_id
            )
            entities.append(EedomusTextSensor(coordinator, periph_id))
            continue

        # Check if this sensor has children that should be aggregated
        if periph_id in parent_to_children and len(parent_to_children[periph_id]) > 0:
            # Create aggregated sensor entity (similar to RGBW light)
            entities.append(
                EedomusAggregatedSensor(
                    coordinator,
                    periph_id,
                    parent_to_children[periph_id],
                )
            )
        else:
            # Create regular sensor entity
            entities.append(EedomusSensor(coordinator, periph_id))

    # Create one battery sensor per device
    for periph_id, redundant_ids in _battery_peripherals(all_peripherals).items():
        entities.append(EedomusBatterySensor(coordinator, periph_id))
        _remove_battery_sensors(hass, entry, redundant_ids)

    # Create one last contact sensor per physical device
    device_ids = {
        device_periph_id(all_peripherals, periph_id) for periph_id in all_peripherals
    }
    for device_id in sorted(device_ids, key=periph_id_sort_key):
        if power_source(coordinator, device_id):
            entities.append(EedomusLastContactSensor(coordinator, device_id))

    # Add timing sensors if they exist in the coordinator
    if hasattr(coordinator, "_timing_sensors") and coordinator._timing_sensors:
        entities.extend(coordinator._timing_sensors)
        _LOGGER.info(
            "📊 Added %d refresh timing sensors", len(coordinator._timing_sensors)
        )

    # Add history sensors if they exist in the coordinator
    if hasattr(coordinator, "_history_sensors") and coordinator._history_sensors:
        entities.extend(coordinator._history_sensors)
        _LOGGER.info("📊 Added %d history sensors", len(coordinator._history_sensors))

    # Add volume sensors if they exist in the coordinator
    if hasattr(coordinator, "_volume_sensors") and coordinator._volume_sensors:
        _LOGGER.debug(
            "📊 Found %d volume sensors in coordinator, adding to entities",
            len(coordinator._volume_sensors),
        )
        entities.extend(coordinator._volume_sensors)
        _LOGGER.info(
            "📊 Added %d endpoint volume sensors", len(coordinator._volume_sensors)
        )
    else:
        _LOGGER.warning(
            "⚠️  No volume sensors found in coordinator (hasattr: %s, value: %s)",
            hasattr(coordinator, "_volume_sensors"),
            getattr(coordinator, "_volume_sensors", "N/A"),
        )

    async_add_entities(entities)


def _battery_level(periph) -> int | None:
    """Return the battery level of a peripheral, None if it has no valid one."""
    battery = str((periph or {}).get("battery") or "").strip()
    if not battery:
        return None
    try:
        level = int(battery)
    except ValueError:
        _LOGGER.debug(
            "Invalid battery level for %s: %s", periph.get("name", "unknown"), battery
        )
        return None
    return level if 0 <= level <= 100 else None


def _battery_peripherals(peripherals: dict) -> dict[str, list[str]]:
    """Choose the peripheral giving the battery level of each device.

    The channels of a battery-powered module all report the same battery: the
    level of the parent is used, or else the one of the first child that has
    one. Returns, for each chosen peripheral, the others of its device that
    report a level too: one that has gone silent may well be back later.
    """
    devices = {}
    for periph_id in sorted(peripherals, key=periph_id_sort_key):
        device_id = device_periph_id(peripherals, periph_id)
        devices.setdefault(device_id, []).append(periph_id)
    chosen = {}
    for device_id, periph_ids in devices.items():
        periph_ids.sort(key=lambda periph_id: periph_id != device_id)
        with_level = [
            periph_id
            for periph_id in periph_ids
            if _battery_level(peripherals[periph_id]) is not None
        ]
        if with_level:
            chosen[with_level[0]] = with_level[1:]
    return chosen


def _remove_battery_sensors(hass, entry, periph_ids: list[str]) -> None:
    """Remove the battery sensors former releases created for peripherals."""
    registry = er.async_get(hass)
    for periph_id in periph_ids:
        entity_id = registry.async_get_entity_id(
            "sensor", DOMAIN, f"{entry.entry_id}_{periph_id}_battery"
        )
        if entity_id:
            _LOGGER.info("Removing redundant battery sensor %s", entity_id)
            registry.async_remove(entity_id)


def is_system_sensor(periph, mapping=None):
    """Check if a peripheral is a system sensor that should be attached to eedomus box."""
    periph_id = periph.get("periph_id")  # Fix: periph_id instead of usage_id
    name = periph.get("name", "").lower()

    # First check if mapping explicitly marks this as internal box sensor
    if mapping and mapping.get("internal_box_eedomus", False):
        return True

    # System sensors by periph_id (per the logs)
    # CPU, free space, messages — the box reports these system periphs in French
    system_periph_ids = {"1061603", "1061604", "1061606"}

    # Check by periph_id
    if periph_id in system_periph_ids:
        return True

    # Check by name patterns
    if "box" in name or "eedomus" in name:
        return True

    return False


class EedomusSensor(EedomusEntity, SensorEntity):
    """Representation of an eedomus sensor."""

    _attr_device_class = None
    _attr_native_unit_of_measurement = None
    _attr_state_class = None

    def __init__(self, coordinator, periph_id):
        """Initialize the sensor."""
        super().__init__(coordinator, periph_id)
        periph_info = self._get_periph_data(periph_id)
        if periph_info is None:
            _LOGGER.warning(f"Peripheral data not found for sensor {periph_id}")
            return

        _LOGGER.debug(
            "Initializing sensor entity for %s (periph_id=%s)",
            periph_info.get("name", "unknown"),
            periph_id,
        )

        # Check if this is a system sensor and should be attached to eedomus box
        # Get the mapping for this device to check internal_box_eedomus parameter
        from .entity import map_device_to_ha_entity

        periph_data = self._get_periph_data()
        all_devices = (
            self.coordinator.get_box_peripherals()
            if hasattr(self.coordinator, "get_box_peripherals")
            else {}
        )
        device_mapping = (
            map_device_to_ha_entity(
                periph_data, all_devices, coordinator=self.coordinator
            )
            if periph_data
            else {}
        )

        if is_system_sensor(periph_data, device_mapping):
            from .entity import get_entry_prefix

            box_id = f"eedomus_box_main_{get_entry_prefix(coordinator)}"
            self._attr_device_info = DeviceInfo(
                identifiers={(DOMAIN, box_id)},
                name="Box eedomus",
                manufacturer="Eedomus",
                model="Eedomus Box",
                sw_version="Unknown",
            )
            _LOGGER.info(
                "🔗 Attached system sensor %s to Box eedomus",
                periph_info.get("name", "unknown"),
            )

        # Set sensor-specific attributes based on ha_subtype
        # Use ha_subtype from device_mapping if available (to apply specific mappings)
        if device_mapping and periph_id == "1061604":  # Debug for Espace libre Box
            _LOGGER.debug("DEBUG: device_mapping for 1061604: %s", device_mapping)
        periph_type = (
            device_mapping.get("ha_subtype")
            if device_mapping and "ha_subtype" in device_mapping
            else periph_info.get("ha_subtype")
        )
        if periph_id == "1061604":  # Debug for Espace libre Box
            _LOGGER.debug(
                "DEBUG: periph_type for 1061604: %s (from device_mapping: %s, from periph_info: %s)",
                periph_type,
                device_mapping.get("ha_subtype") if device_mapping else "None",
                periph_info.get("ha_subtype"),
            )

        # "text_sensor" rules carry no subtype: they are text by definition
        self._is_text = False
        if periph_info.get("ha_entity") == "text_sensor" and not periph_type:
            periph_type = "text"

        if periph_type == "text":
            # Text sensors have no device class and publish non-numeric states
            self._is_text = True
        else:
            self._attr_device_class, self._attr_native_unit_of_measurement = (
                sensor_class_and_unit(
                    periph_info.get("unit"),
                    periph_type,
                    *SUBTYPE_DEFAULTS.get(periph_type, (None, None)),
                )
            )
            # Without a state class, the recorder compiles no long-term
            # statistics: the sensor is missing from the statistics graphs
            self._attr_state_class = sensor_state_class(self._attr_device_class)

        # Set icon from entity_specifics if available
        entity_specifics = periph_info.get("entity_specifics", {})
        if "icon" in entity_specifics:
            self._attr_icon = entity_specifics["icon"]
        elif periph_type == "cpu_usage" or periph_type == "cpu":
            self._attr_icon = "mdi:cpu-64-bit"
        elif periph_type == "disk_free_space":
            self._attr_icon = "mdi:harddisk"

    @property
    def native_value(self):
        """Return the state of the sensor."""
        periph_data = self._get_periph_data()
        if periph_data is None:
            _LOGGER.warning(
                f"Cannot get native_value: peripheral data not found for {self._periph_id}"
            )
            return None

        value = periph_data.get("last_value")
        _LOGGER.debug(
            "Sensor %s (periph_id=%s) native_value: %s",
            periph_data.get("name", "unknown"),
            self._periph_id,
            value,
        )

        # Text sensor: publish the description / text, never convert to a number
        if getattr(self, "_is_text", False):
            text_value = resolve_display_value(periph_data)
            _LOGGER.debug(
                "📝 Text sensor %s (periph_id=%s) - value: '%s'",
                periph_data.get("name", "unknown"),
                self._periph_id,
                text_value,
            )
            return text_value

        # Handle empty or invalid values
        if not value or value == "":
            _LOGGER.debug(
                "Missing or empty value for sensor %s (periph_id=%s)",
                self.coordinator.data[self._periph_id].get("name", "unknown"),
                self._periph_id,
            )
            return None  # Return None to indicate unavailable value

        # Handle non-standard value formats (e.g., "8 (31)")
        if isinstance(value, str) and "(" in value:
            # Extract the first part of the value (e.g., "8" from "8 (31)")
            value = value.split("(")[0].strip()
            _LOGGER.debug(
                "Non-standard value format corrected for sensor %s (periph_id=%s): %s -> %s",
                self.coordinator.data[self._periph_id].get("name", "unknown"),
                self._periph_id,
                value,
                value,
            )

        # Check if value is numeric before conversion
        if isinstance(value, (int, float)):
            return float(value)
        elif isinstance(value, str) and value.replace(".", "", 1).lstrip("-").isdigit():
            return float(value)
        else:
            _LOGGER.debug(
                "Non-numeric value for sensor %s (periph_id=%s): '%s' - returning as None",
                self.coordinator.data[self._periph_id].get("name", "unknown"),
                self._periph_id,
                value,
            )
            return None  # Return None if not numeric

    @property
    def extra_state_attributes(self):
        """Return the state attributes."""
        attrs = {}
        if self.coordinator.data is not None:
            periph_data = self.coordinator.data.get(self._periph_id, {})
        else:
            periph_data = {}

        if "history" in periph_data:
            attrs["history"] = periph_data["history"]

        if "value_list" in periph_data:
            attrs["value_list"] = periph_data["value_list"]

        return attrs


class EedomusAggregatedSensor(EedomusSensor):
    """Representation of an eedomus aggregated sensor, combining parent and child devices."""

    def __init__(self, coordinator, periph_id, child_devices):
        """Initialize the aggregated sensor with parent and child devices."""
        super().__init__(coordinator, periph_id)
        self._parent_id = periph_id
        self._parent_device = self.coordinator.data[periph_id]
        self._child_devices = {child["periph_id"]: child for child in child_devices}

        _LOGGER.debug(
            "Initializing aggregated sensor %s (periph_id=%s) with children: %s",
            self._parent_device["name"],
            self._parent_id,
            ", ".join(
                f"{child['name']} (periph_id={child['periph_id']})"
                for child in child_devices
            ),
        )

    @property
    def native_value(self):
        """Return the aggregated value from parent and children."""
        parent_value = super().native_value

        # Example: sum values from children for energy sensors
        if self._parent_device.get("ha_subtype") == "energy":
            total = parent_value
            if self.coordinator.data is not None:
                for child_id in self._child_devices:
                    child_data = self.coordinator.data.get(child_id, {})
                    if has_no_value(child_data) or is_unreachable(child_data):
                        continue
                    try:
                        total = (total or 0) + float(child_data["last_value"])
                    except (ValueError, TypeError):
                        continue
            return total

        # For other types, just return parent value
        return parent_value

    @property
    def extra_state_attributes(self):
        """Return extended state attributes including child values."""
        # Get parent's extra state attributes (which is a dict, not a method)
        attrs = super().extra_state_attributes

        # Create a new dict to avoid modifying the parent's attributes
        result_attrs = dict(attrs) if attrs else {}

        # Add child device values
        child_attrs = {}
        if self.coordinator.data is not None:
            for child_id, child in self._child_devices.items():
                child_data = self.coordinator.data.get(child_id, {})
                child_attrs[child_id] = {
                    "name": child_data.get("name"),
                    "value": child_data.get("last_value"),
                    "unit": child_data.get("unit"),
                    "type": child_data.get("ha_subtype"),
                }

        result_attrs["child_devices"] = child_attrs
        return result_attrs


# In sensor.py
class EedomusHistoryProgressSensor(EedomusEntity, SensorEntity):
    """Sensor displaying the history import progress."""

    _name_suffix = "(History Progress)"

    def __init__(self, coordinator, device_data):
        super().__init__(
            coordinator, periph_id=device_data["periph_id"]  # Simple string
        )
        from .entity import get_entry_prefix

        self._attr_unique_id = f"{get_entry_prefix(coordinator)}_eedomus_history_progress_{device_data['periph_id']}"
        self._attr_icon = "mdi:progress-clock"

    @property
    def native_value(self):
        """Return the progress percentage."""
        progress = self.coordinator._history_progress.get(self._device_id, {})
        if progress.get("completed"):
            return 100
        return 0  # To be improved with real estimation

    @property
    def extra_state_attributes(self):
        """Return details about the progress."""
        progress = self.coordinator._history_progress.get(self._device_id, {})
        return {
            "last_timestamp": progress.get("last_timestamp", 0),
            "completed": progress.get("completed", False),
            "last_import": (
                datetime.fromtimestamp(progress.get("last_timestamp", 0)).isoformat()
                if progress.get("last_timestamp")
                else "Not started"
            ),
        }


class EedomusBatterySensor(EedomusEntity, SensorEntity):
    """
    Battery sensor entity for eedomus devices.

    This class implements battery sensors as child entities of main devices.
    It provides battery level information and status monitoring.
    """

    _name_suffix = "Battery"

    def __init__(self, coordinator, periph_id):
        """Initialize the battery sensor."""
        super().__init__(coordinator, periph_id)

        # Configure battery sensor attributes
        from .entity import get_entry_prefix

        self._attr_unique_id = f"{get_entry_prefix(coordinator)}_{periph_id}_battery"
        self._attr_device_class = "battery"
        self._attr_native_unit_of_measurement = "%"
        self._attr_state_class = "measurement"

        _LOGGER.debug(
            "🔋 Initialized battery sensor for %s (periph_id=%s)",
            self._log_name,
            periph_id,
        )

    @property
    def native_value(self) -> int | None:
        """Return the battery level."""
        return _battery_level(self._get_periph_data())

    @property
    def available(self) -> bool:
        """Return True if battery data is available."""
        return self.native_value is not None and not self._is_silent()

    @property
    def extra_state_attributes(self) -> dict:
        """Return additional state attributes."""
        periph_data = self._get_periph_data() or {}
        battery_level = self.native_value

        # Determine battery status
        battery_status = "Unknown"
        if battery_level is not None:
            if battery_level >= 75:
                battery_status = "High"
            elif battery_level >= 50:
                battery_status = "Medium"
            elif battery_level >= 25:
                battery_status = "Low"
            else:
                battery_status = "Critical"

        return {
            "device_name": periph_data.get("name", ""),
            "device_id": self._periph_id,
            "device_type": periph_data.get("usage_name", ""),
            "battery_status": battery_status,
            "parent_device": periph_data.get("name", ""),
        }

    async def async_update(self) -> None:
        """Update the battery sensor."""
        await super().async_update()
        _LOGGER.debug(
            "🔋 Updated battery sensor %s: %s%%", self._log_name, self.native_value
        )


class EedomusLastContactSensor(EedomusEntity, SensorEntity):
    """Last contact of a device (see last_contact.py)."""

    _attr_translation_key = "last_contact"

    def __init__(self, coordinator, periph_id):
        """Initialize the last contact sensor."""
        super().__init__(coordinator, periph_id)
        self._attr_unique_id = f"{self._entry_prefix}_{periph_id}_last_contact"
        self._attr_device_class = SensorDeviceClass.TIMESTAMP
        self._attr_entity_category = EntityCategory.DIAGNOSTIC

    def _update_name(self) -> None:
        """Keep the translated name: it does not depend on the box."""

    @property
    def available(self) -> bool:
        """Stay available for a silent device: that is when it is useful."""
        return self.coordinator.last_update_success

    @property
    def native_value(self) -> datetime | None:
        """Return the date of the last contact."""
        return last_contact(self.coordinator, self._periph_id)

    @property
    def extra_state_attributes(self) -> dict:
        """Return which of the two timeouts applies to the device."""
        return {"power_source": power_source(self.coordinator, self._periph_id)}
