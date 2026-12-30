"""Base entity for eedomus integration."""

from __future__ import annotations

import json
import os
import re
from datetime import datetime

from homeassistant.helpers.entity import DeviceInfo, Entity
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import ATTR_PERIPH_ID, DOMAIN
from .device_mapping import load_and_merge_yaml_mappings, load_yaml_mappings
from .entity_ids import PeriphEntityIdMixin
from .log import get_logger
from .mapping_registry import print_mapping_summary, register_device_mapping
from .mapping_rules import evaluate_conditions
from .module_models import identify_module
from .value_resolver import is_unreachable

# Logger first: the manifest-read except below logs through it —
# assigning it after the try raised NameError exactly when the
# warning should fire (ticket 117).
_LOGGER = get_logger(__name__)

# Set on the mappings that come from the custom mapping of the user: the
# integration must not second-guess them.
MAPPED_BY_USER = "mapped_by_user"

# Get version from manifest.json
try:
    manifest_path = os.path.join(os.path.dirname(__file__), "manifest.json")
    with open(manifest_path, "r") as f:
        manifest_data = json.load(f)
        VERSION = manifest_data.get("version", "unknown")
except Exception as e:
    VERSION = "unknown"
    _LOGGER.warning("Failed to read version from manifest.json: %s", e)


def _get_config_value(entry, option_name, default_value=None):
    """Get a configuration value from entry, trying options first, then data, then default.

    This function handles the Home Assistant bug where entry.options may be empty or None.
    It provides a consistent fallback mechanism to ensure options work even if HA doesn't
    persist them correctly.

    Args:
        entry: The config entry
        option_name: The option name to retrieve
        default_value: The default value if not found in options or data

    Returns:
        The value for the option, or default_value if not found
    """
    # Try options first (may be empty due to HA bug)
    if hasattr(entry.options, "items") and entry.options:
        value = entry.options.get(option_name)
        if value is not None:
            return value

    # Fall back to data
    if hasattr(entry.data, "items") and entry.data:
        value = entry.data.get(option_name)
        if value is not None:
            return value

    # Return default
    return default_value


# Global variable to store loaded mappings
# NOTE: DEVICE_MAPPINGS is initialized at module load time using synchronous YAML loading.
# This triggers a single blocking warning during Home Assistant startup, which is acceptable.
# All runtime operations use the coordinator's async-loaded cache via get_yaml_config_sync().
# This architecture follows Home Assistant patterns where module initialization may have
# blocking I/O warnings, but runtime operations are fully asynchronous.
DEVICE_MAPPINGS = None

# Initialize YAML mappings when module is loaded
try:
    _LOGGER.debug("🚀 Starting DEVICE_MAPPINGS initialization...")
    DEVICE_MAPPINGS = load_and_merge_yaml_mappings()

    if DEVICE_MAPPINGS:
        _LOGGER.debug("✅ YAML device mappings initialized successfully")

        # Critical checks for dynamic properties
        dynamic_props = DEVICE_MAPPINGS.get("dynamic_entity_properties", {})
        specific_overrides = DEVICE_MAPPINGS.get(
            "specific_device_dynamic_overrides", {}
        )

        _LOGGER.debug("📊 DEVICE_MAPPINGS summary:")
        _LOGGER.debug(
            "   📋 Usage ID mappings: %d",
            len(DEVICE_MAPPINGS.get("usage_id_mappings", {})),
        )
        _LOGGER.debug(
            "   🤖 Advanced rules: %d", len(DEVICE_MAPPINGS.get("advanced_rules", []))
        )
        _LOGGER.debug(
            "   📝 Name patterns: %d", len(DEVICE_MAPPINGS.get("name_patterns", []))
        )
        _LOGGER.debug("   ⚡ Dynamic entity properties: %s", dynamic_props)
        _LOGGER.debug("   🎛️ Specific device overrides: %s", specific_overrides)
        _LOGGER.debug(
            "   🎯 Specific device mappings: %d",
            len(DEVICE_MAPPINGS.get("specific_device_mappings", {})),
        )

        # Critical error if dynamic properties are missing
        if not dynamic_props:
            _LOGGER.error("❌ CRITICAL ERROR: dynamic_entity_properties is empty!")
            _LOGGER.error("❌ This will cause ALL devices to be treated as static!")
            _LOGGER.error(
                "❌ No partial refresh will work - performance will be severely impacted!"
            )
            _LOGGER.error("❌ Check YAML file and loading process immediately!")
        else:
            _LOGGER.debug("✅ Dynamic properties loaded: %s", dynamic_props)

        if not specific_overrides:
            _LOGGER.debug("⚠️  No specific device overrides (this is normal)")
        else:
            _LOGGER.debug("✅ Specific device overrides loaded: %s", specific_overrides)

    else:
        _LOGGER.error("❌ CRITICAL ERROR: DEVICE_MAPPINGS is None or empty!")
        _LOGGER.error("❌ This will cause complete failure of device mapping!")
        raise Exception("DEVICE_MAPPINGS initialization failed - cannot continue")

except Exception as e:
    _LOGGER.error("❌ CRITICAL ERROR: Failed to initialize YAML mappings: %s", e)
    _LOGGER.error("❌ This is a fatal error - device mapping will not work!")
    import traceback

    _LOGGER.error("Exception details: %s", traceback.format_exc())
    _LOGGER.warning("⚠️  Using fallback mapping configuration - expect major issues!")

    # Fallback configuration with error tracking
    DEVICE_MAPPINGS = {
        "usage_id_mappings": {},
        "advanced_rules": [],
        "name_patterns": [],
        "dynamic_entity_properties": {},
        "specific_device_dynamic_overrides": {},
        "default_mapping": {
            "ha_entity": "sensor",
            "ha_subtype": "unknown",
            "justification": "Fallback mapping - YAML loading failed!",
        },
        "_initialization_error": str(e),
    }

    _LOGGER.error("❌ DEVICE_MAPPINGS set to fallback: %s", DEVICE_MAPPINGS)

# Load name patterns for device name matching
try:
    # Try to get YAML config via coordinator if available (uses cached async-loaded config)
    if "coordinator" in locals() and hasattr(coordinator, "get_yaml_config_sync"):
        yaml_config = coordinator.get_yaml_config_sync()
    else:
        # Fallback to synchronous loading (during initialization)
        yaml_config = load_yaml_mappings()  # Sync loading
    NAME_PATTERNS = yaml_config.get("name_patterns", []) if yaml_config else []
    _LOGGER.info("Loaded %d name patterns from YAML configuration", len(NAME_PATTERNS))
except Exception as e:
    _LOGGER.error("Failed to load name patterns: %s", e)
    NAME_PATTERNS = []


def get_coordinator_entry_id(coordinator):
    """Return the config entry id tied to this coordinator, or None.

    The single walk of coordinator.config_entry.entry_id: prefixes
    (get_entry_prefix) and registry lifecycle tagging
    (map_device_to_ha_entity) share it so the two can never drift.
    """
    entry = getattr(coordinator, "config_entry", None)
    return getattr(entry, "entry_id", None)


def get_entry_prefix(coordinator) -> str:
    """Return the config entry id tied to this coordinator's box.

    Used to prefix unique_id / device identifiers so that two peripherals
    with the same numeric periph_id on two different eedomus boxes never
    collide in Home Assistant's entity/device registries. Falls back to a
    fixed string only if a coordinator without a config_entry is ever passed
    (should not happen in normal operation), to avoid a hard crash.
    """
    return get_coordinator_entry_id(coordinator) or "unknown_entry"


def periph_id_sort_key(periph_id: str) -> tuple[int, str]:
    """Sort peripheral ids in numeric order."""
    return len(periph_id), periph_id


def device_periph_id(data: dict, periph_id: str) -> str:
    """Return the id of the peripheral whose device a peripheral belongs to.

    A child belongs to the device of its parent, if the box reports the latter.
    """
    parent_id = (data.get(periph_id) or {}).get("parent_periph_id")
    return parent_id if parent_id and parent_id in data else periph_id


def strip_room_name(name: str, room: str) -> str:
    """Remove the room name the box adds at the end of a peripheral name.

    The API returns "Spots Kitchen" for the peripheral "Spots" of the room
    "Kitchen", and "Spots Kitchen 2" for the next one of the same name: the
    number stays. Only one room name goes: "Leak Kitchen Kitchen" was named
    "Leak Kitchen" by the user. A name made of the room alone stays.
    """
    if not room:
        return name
    match = re.fullmatch(rf"(.*\S)\s+{re.escape(room)}(\s+\d+)?", name, re.DOTALL)
    return f"{match[1]}{match[2] or ''}" if match else name


def periph_name(periph: dict | None) -> str:
    """Return the name of a peripheral, without its room, empty if it has none."""
    # The API or the webhook may deliver a numeric name
    name, room = (
        str((periph or {}).get(field) or "").strip() for field in ("name", "room_name")
    )
    return strip_room_name(name, room)


def device_name(data: dict, device_id: str) -> str:
    """Return the name of a device: the one of its peripheral on the box."""
    return periph_name(data.get(device_id)) or f"Unknown Device ({device_id})"


def strip_device_name(name: str, device: str) -> str:
    """Remove the device name a peripheral name starts with, if any.

    "Relay channel 1" is "Channel 1" in the device "Relay", but "Relays" stays.
    """
    start, rest = name[: len(device)], name[len(device) :]
    if not device or start.casefold() != device.casefold():
        return name
    if rest and rest[0] not in " -:":
        return name
    rest = rest.lstrip(" -:")
    # Capitalized like Home Assistant does, unless in mixed case ("eCO2")
    if rest.partition(" ")[0].islower():
        rest = rest[0].upper() + rest[1:]
    return rest


class EedomusEntity(PeriphEntityIdMixin, CoordinatorEntity):
    """Base class for eedomus entities.

    Provides common functionality for all eedomus device entities in Home Assistant.
    Handles device information, state updates, and value setting operations.
    """

    _attr_has_entity_name = True
    # What the entity is about, when not the peripheral itself ("Battery")
    _name_suffix: str | None = None

    def __init__(self, coordinator, periph_id: str):
        """Initialize the entity.

        Sets up the entity with coordinator reference and peripheral ID.
        Loads device data and sets up basic entity properties like name and unique ID.
        """
        super().__init__(coordinator)
        self._periph_id = periph_id
        self._entry_prefix = get_entry_prefix(coordinator)

        # Safe access to coordinator data
        periph_data = self._get_periph_data(periph_id)
        if periph_data is None:
            _LOGGER.warning(
                f"Peripheral data not found for {periph_id}, using fallback"
            )
            self._parent_id = None
        else:
            self._parent_id = periph_data.get("parent_periph_id", None)
        self._attr_unique_id = f"{self._entry_prefix}_{periph_id}"

        # Re-evaluated on every coordinator refresh
        self._update_name()

    def _is_parent_peripheral(self) -> bool:
        """Return True when another peripheral references this one as parent."""
        data = getattr(self.coordinator, "data", None) or {}
        return any(
            isinstance(item, dict) and item.get("parent_periph_id") == self._periph_id
            for item in data.values()
        )

    def _update_name(self) -> None:
        """Name the entity after the peripheral, as currently named on the box.

        has_entity_name is always on: Home Assistant puts the device name in
        front, keeps the name the user may have given apart, and goes back to
        this one when the user resets it. The entity the device is named
        after has no name of its own, the others lose the device name that
        starts theirs.

        Without a name on the box, the name is a translated fallback:
        Home Assistant only looks for it when _attr_name is not set at all.
        """
        data = getattr(self.coordinator, "data", None) or {}
        device_id = device_periph_id(data, self._periph_id)
        name = periph_name(data.get(self._periph_id))
        if name or self._name_suffix:
            self._attr_translation_key = None
            self._attr_translation_placeholders = None
            if self._periph_id == device_id:
                name = None
            elif name:
                name = strip_device_name(name, periph_name(data.get(device_id)))
            else:
                name = f"Unknown Device ({self._periph_id})"
            parts = [part for part in (name, self._name_suffix) if part]
            self._attr_name = " ".join(parts) or None
            return
        if hasattr(self, "_attr_name"):
            del self._attr_name
        if self._is_parent_peripheral():
            self._attr_translation_key = "unknown_parent"
            self._attr_translation_placeholders = {"parent_id": self._periph_id}
        else:
            self._attr_translation_key = "unknown_device"
            self._attr_translation_placeholders = {"periph_id": self._periph_id}

    @property
    def _log_name(self) -> str:
        """Return the name of the peripheral, or its id."""
        return periph_name(self._get_periph_data()) or self._periph_id

    def _handle_coordinator_update(self) -> None:
        """Follow the name of the box before writing the new state."""
        self._update_name()
        super()._handle_coordinator_update()

    def _get_periph_data(self, periph_id: str = None):
        """Get peripheral data from coordinator.

        Safely retrieves device data from the coordinator's data store.
        Returns None if data is not available or coordinator is not properly initialized.
        """
        if not hasattr(self.coordinator, "data") or not self.coordinator.data:
            return None
        # Use self._periph_id if no periph_id is provided
        periph_id = periph_id or self._periph_id
        return self.coordinator.data.get(periph_id)

    @property
    def available(self) -> bool:
        """Return False as well when the box cannot reach the peripheral."""
        return super().available and not is_unreachable(self._get_periph_data() or {})

    @property
    def device_info(self) -> DeviceInfo:
        """Return device information.

        Constructs device information for Home Assistant's device registry.
        Handles parent-child relationships and provides proper device hierarchy information.
        """
        entry_prefix = get_entry_prefix(self.coordinator)
        data = getattr(self.coordinator, "data", None) or {}
        # A child shares the device of its parent
        device_id = device_periph_id(data, self._periph_id)
        device_data = data.get(device_id)
        if not device_data:
            return DeviceInfo(
                identifiers={(DOMAIN, f"{entry_prefix}_{device_id}")},
                name=device_name(data, device_id),
            )

        manufacturer, model = self._identify_module(data, device_id)
        device_info_kwargs = {
            "identifiers": {(DOMAIN, f"{entry_prefix}_{device_id}")},
            "name": device_name(data, device_id),
            # None clears the values given by the former releases
            "manufacturer": manufacturer,
            "model": model,
        }
        # Home Assistant only uses the area to create the device: an
        # existing device keeps its area whatever the options say
        if area := self._suggested_area(device_data):
            device_info_kwargs["suggested_area"] = area
        # Add via_device_id if box device ID is available
        if (
            hasattr(self.coordinator, "box_device_id")
            and self.coordinator.box_device_id
        ):
            device_info_kwargs["via_device_id"] = self.coordinator.box_device_id

        return DeviceInfo(**device_info_kwargs)

    def _suggested_area(self, device_data: dict) -> str | None:
        """Return the area a new device goes in: its room's (room_areas.py)."""
        # Imported here: room_areas builds on this module
        from .room_areas import room_of, suggested_area

        entry = getattr(self.coordinator, "config_entry", None)
        if entry is None:
            return None
        return suggested_area(self.coordinator.hass, entry, *room_of(device_data))

    @staticmethod
    def _identify_module(data: dict, device_id: str) -> tuple[str | None, str | None]:
        """Return the manufacturer and the model of a device.

        The identifiers of the module are those of the peripheral of the
        device, or else of the first of its children that has some.
        """
        if module := identify_module(data[device_id]):
            return module
        children = (
            periph_id
            for periph_id, periph in data.items()
            if periph.get("parent_periph_id") == device_id
        )
        for child_id in sorted(children, key=periph_id_sort_key):
            if module := identify_module(data[child_id]):
                return module
        return None, None

    async def async_update(self):
        """Update the entity state.

        Triggers a refresh of the entity's state by requesting new data from the coordinator.
        Ensures the entity reflects the current state from the eedomus API.
        """
        await self.coordinator.async_request_refresh()

    async def async_added_to_hass(self):
        """Call when the entity is added to Home Assistant.

        Performs setup tasks when the entity is first added to Home Assistant.
        Schedules initial state update to ensure the entity has current data.
        """
        await super().async_added_to_hass()
        # Schedule a regular update to ensure consistency
        self.async_schedule_update_ha_state()

    async def async_set_value(self, value: str) -> dict | None:
        """Set the value of the peripheral using the eedomus service.

        Sends a command to change the device's state through the eedomus integration service.
        Used by entity-specific implementations to control devices.

        Args:
            value: The value to set (string representation)

        Returns:
            The response from the service call, or None if service not available
        """
        try:
            # Call the eedomus.set_value service
            # Note: return_response=False because the service doesn't return responses
            return await self.hass.services.async_call(
                DOMAIN,
                "set_value",
                {
                    "device_id": self._periph_id,
                    "value": value,
                },
                blocking=True,
                return_response=False,
            )
        except Exception as e:
            _LOGGER.error(
                "Failed to set value for %s (periph_id=%s) to %s: %s",
                self._log_name,
                self._periph_id,
                value,
                e,
            )
            return None


def map_device_to_ha_entity(
    device_data,
    all_devices=None,
    default_ha_entity: str = "sensor",
    coordinator=None,
    parent_child_relations=None,
):
    """Map an eedomus device to a Home Assistant entity.

    Core device mapping function that determines how eedomus devices are represented
    in Home Assistant. Uses a priority-based approach to find the best entity mapping.

    Args:
        coordinator: Optional coordinator instance for async YAML loading
        parent_child_relations: Pre-computed parent-child relationships to resolve timing issues

    Priority order:
    1. Advanced rules (parent-child relationships, RGBW detection)
    2. Specific critical cases (usage_id-based)
    3. Usage ID mapping
    4. Name pattern matching
    5. Default mapping

    Args:
        device_data: Dictionary containing device information from eedomus API
        all_devices: Dictionary of all devices for advanced rule evaluation
        default_ha_entity: Fallback entity type if no mapping found
        parent_child_relations: Pre-computed parent-child relationships for efficient lookup

    Returns:
        Dictionary with ha_entity, ha_subtype, and justification keys
    """
    periph_id = device_data["periph_id"]

    # Read the mapping the coordinator loaded at setup (HA storage canon).
    # The module-level DEVICE_MAPPINGS is loaded once at import time and
    # never refreshed, so it can miss the user's custom mapping.
    _mappings = DEVICE_MAPPINGS
    if coordinator is not None and hasattr(coordinator, "get_yaml_config_sync"):
        try:
            _mappings = coordinator.get_yaml_config_sync() or DEVICE_MAPPINGS
        except Exception:  # cache not loaded yet: keep the import-time mapping
            _mappings = DEVICE_MAPPINGS
    periph_name = device_data["name"]
    usage_id = device_data.get("usage_id")
    # Registry lifecycle: the coordinator belongs to one config entry -
    # its id ties every registration below to that entry so a reload
    # can prune the previous wave's registrations (get_coordinator_entry_id
    # is the single shared walk of coordinator.config_entry).
    registry_entry_id = get_coordinator_entry_id(coordinator)

    _LOGGER.debug(
        "Mapping device: %s (%s, usage_id=%s)", periph_name, periph_id, usage_id
    )

    # Specific debug for device 1269454 (known RGBW)
    if periph_id == "1269454":
        _LOGGER.debug(
            "🔍 SPECIAL DEBUG: Starting advanced rules evaluation for RGBW device 1269454"
        )

    # Fix: Ensure all_devices is never None or empty - create empty dict if needed
    if all_devices is None or not all_devices:
        _LOGGER.warning(
            "⚠️  all_devices is None or empty, creating empty dict to allow advanced rules evaluation"
        )
        all_devices = {}

    # Priority 1: Advanced rules (requires all_devices)
    # Use the pre-converted dict format from device_mapping.py
    if periph_id == "1269454":
        _LOGGER.debug(
            "SPECIAL DEBUG (v%s): Device 1269454 - advanced_rules type: %s",
            VERSION,
            type(_mappings.get("advanced_rules")),
        )
        _LOGGER.debug(
            "SPECIAL DEBUG (v%s): Device 1269454 - advanced_rules_dict type: %s",
            VERSION,
            type(_mappings.get("advanced_rules_dict")),
        )
        _LOGGER.debug(
            "SPECIAL DEBUG (v%s): Device 1269454 - advanced_rules_dict content: %s",
            VERSION,
            _mappings.get("advanced_rules_dict"),
        )

    # Use the pre-converted dict format if available, otherwise fall back to old conversion
    if "advanced_rules_dict" in _mappings and isinstance(
        _mappings["advanced_rules_dict"], dict
    ):
        advanced_rules_dict = _mappings["advanced_rules_dict"]
        _LOGGER.debug(
            "✅ Using pre-converted advanced_rules_dict with %d rules",
            len(advanced_rules_dict),
        )
    else:
        # Fallback to old conversion method for backward compatibility
        advanced_rules_dict = {}
        if isinstance(_mappings.get("advanced_rules"), list):
            # Convert list of rules to dict format for compatibility
            for rule in _mappings.get("advanced_rules", []):
                if isinstance(rule, dict) and "name" in rule:
                    advanced_rules_dict[rule["name"]] = rule
        else:
            advanced_rules_dict = _mappings.get("advanced_rules", {})
        _LOGGER.debug("⚠️  Using fallback conversion method for advanced rules")

    # Debug: Log if advanced_rules_dict is empty
    if not advanced_rules_dict:
        _LOGGER.debug(
            "🔍 advanced_rules_dict is empty for device %s (%s) - no advanced rules configured",
            periph_name,
            periph_id,
        )
    else:
        _LOGGER.debug(
            "✅ advanced_rules_dict has %d rules for device %s (%s)",
            len(advanced_rules_dict),
            periph_name,
            periph_id,
        )
        _LOGGER.debug("✅ Rule names: %s", list(advanced_rules_dict.keys()))

    if periph_id == "1269454":
        _LOGGER.debug(
            "SPECIAL DEBUG: Device 1269454 - checking rgbw_lamp_by_children rule"
        )

        if "rgbw_lamp_by_children" in advanced_rules_dict:
            _LOGGER.debug("SPECIAL DEBUG: rgbw_lamp_by_children rule found")
        else:
            _LOGGER.debug("SPECIAL DEBUG: rgbw_lamp_by_children rule NOT found")

    if periph_id == "1269454":
        _LOGGER.debug("SPECIAL DEBUG: Device 1269454 - analyzing children")

    for rule_name, rule_config in advanced_rules_dict.items():
        if "mapping" not in rule_config:
            # State-conditional custom_rules (condition/actions) carry no
            # mapping and are not evaluated by this engine: skip them
            # rather than call a dict as a function.
            _LOGGER.debug("Skipping rule '%s': it defines no mapping", rule_name)
            continue
        # Debug: Log which rule is being evaluated
        _LOGGER.debug(
            "🔍 Evaluating rule '%s' for device %s (%s)",
            rule_name,
            periph_name,
            periph_id,
        )

        # Special debug for RGBW rules
        if periph_id == "1269454" and rule_name in [
            "rgbw_lamp_by_children",
            "rgbw_lamp_flexible",
        ]:
            _LOGGER.debug(
                "SPECIAL DEBUG: Evaluating RGBW rule '%s' for device 1269454", rule_name
            )

        # Check if we have a condition function or conditions list
        if "condition" in rule_config:
            # Use the condition function if provided
            _LOGGER.debug("🔍 Using condition function for rule '%s'", rule_name)
            condition_result = rule_config["condition"](device_data, all_devices)
        elif "conditions" in rule_config:
            # Evaluate conditions list from YAML with parent-child relationships
            _LOGGER.debug("🔍 Using conditions list for rule '%s'", rule_name)
            condition_result = evaluate_conditions(
                rule_config["conditions"],
                device_data,
                all_devices,
                periph_id,
                rule_name,
                parent_child_relations,
            )
        else:
            _LOGGER.warning("No condition or conditions found in rule: %s", rule_name)
            condition_result = False

        _LOGGER.debug(
            "Advanced rule '%s' for %s (%s): condition_result=%s",
            rule_name,
            periph_name,
            periph_id,
            condition_result,
        )

        # Special debug for device 1269454
        if periph_id == "1269454":
            if rule_name == "rgbw_lamp_by_children":
                _LOGGER.debug(
                    "SPECIAL DEBUG: rgbw_lamp_by_children - usage_id check: %s == %s",
                    device_data.get("usage_id") == "1",
                    device_data.get("usage_id"),
                )
                _LOGGER.debug(
                    "SPECIAL DEBUG: rgbw_lamp_by_children - PRODUCT_TYPE_ID check: %s == %s",
                    device_data.get("PRODUCT_TYPE_ID") == "2304",
                    device_data.get("PRODUCT_TYPE_ID"),
                )
                child_count = sum(
                    1
                    for child_id, child in all_devices.items()
                    if child.get("parent_periph_id") == periph_id
                )
                _LOGGER.debug(
                    "SPECIAL DEBUG: rgbw_lamp_by_children - child_count check: %s >= 4",
                    child_count,
                )
            elif rule_name == "rgbw_lamp_flexible":
                _LOGGER.debug(
                    "SPECIAL DEBUG: rgbw_lamp_flexible - usage_id check: %s == %s",
                    device_data.get("usage_id") == "1",
                    device_data.get("usage_id"),
                )
                total_children = len(
                    [
                        child
                        for child_id, child in all_devices.items()
                        if child.get("parent_periph_id") == periph_id
                    ]
                )
                _LOGGER.debug(
                    "SPECIAL DEBUG: rgbw_lamp_flexible - total_children check: %s >= 4",
                    total_children,
                )

                # Check children names
                children = [
                    child
                    for child_id, child in all_devices.items()
                    if child.get("parent_periph_id") == periph_id
                ]

        if condition_result:
            # Specific log for RGBW debugging
            if rule_name == "rgbw_lamp_by_children":
                rgbw_children = [
                    child
                    for child_id, child in all_devices.items()
                    if child.get("parent_periph_id") == periph_id
                    and child.get("usage_id") == "1"
                ]
                _LOGGER.debug(
                    "RGBW detection for %s (%s): found %d children with usage_id=1: %s",
                    periph_name,
                    periph_id,
                    len(rgbw_children),
                    [c["name"] for c in rgbw_children],
                )

            # Special debug for device 1269454
            if periph_id == "1269454":
                _LOGGER.debug(
                    "SPECIAL DEBUG: Device 1269454 - rule mapping: %s/%s",
                    rule_config["mapping"]["ha_entity"],
                    rule_config["mapping"]["ha_subtype"],
                )
                _LOGGER.debug(
                    "✅ rgbw_lamp_by_children rule APPLIED for device 1269454!"
                )
                _LOGGER.debug(
                    "✅ Mapping: %s:%s",
                    rule_config["mapping"]["ha_entity"],
                    rule_config["mapping"]["ha_subtype"],
                )

            # Special debug for RGBW children (1269455-1269458)
            if periph_id in ["1269455", "1269456", "1269457", "1269458"]:
                _LOGGER.debug(
                    "✅ rgbw_child_brightness rule APPLIED for device %s!", periph_id
                )
                _LOGGER.debug(
                    "✅ Mapping: %s:%s",
                    rule_config["mapping"]["ha_entity"],
                    rule_config["mapping"]["ha_subtype"],
                )

            return _create_mapping(
                rule_config["mapping"],
                periph_name,
                periph_id,
                rule_name,
                "🎯 Advanced rule",
                device_data,
                registry_entry_id,
                by_user=_by_user(_mappings, "advanced_rules", rule_name),
            )

    # Priority 2: Critical specific cases (usage_id)
    specific_cases = {
        "27": ("binary_sensor", "smoke", "🔥 Smoke detector", "fire"),
        "37": ("binary_sensor", "motion", "🚶 Motion sensor", "walking"),
    }

    if usage_id in specific_cases:
        ha_entity, ha_subtype, log_msg, emoji = specific_cases[usage_id]
        return _create_mapping(
            {
                "ha_entity": ha_entity,
                "ha_subtype": ha_subtype,
                "justification": f"{log_msg}: usage_id={usage_id}",
            },
            periph_name,
            periph_id,
            usage_id,
            emoji,
            device_data,
            registry_entry_id,
        )

    # Priority 2.5: Specific per-periph_id mapping (overrides usage_id mapping)
    if (
        periph_id
        and _mappings
        and "specific_device_mappings" in _mappings
        and periph_id in _mappings["specific_device_mappings"]
    ):
        mapping = _mappings["specific_device_mappings"][periph_id].copy()
        _LOGGER.debug(
            "🎯 Specific device mapping applied for %s (%s): %s:%s",
            periph_name,
            periph_id,
            mapping["ha_entity"],
            mapping["ha_subtype"],
        )
        return _create_mapping(
            mapping,
            periph_name,
            periph_id,
            usage_id,
            f"🎯 Specific device mapping",
            device_data,
            registry_entry_id,
            by_user=_by_user(_mappings, "specific_device_mappings", periph_id),
        )

    # Priority 3: usage_id-based mapping
    if usage_id and _mappings and usage_id in _mappings["usage_id_mappings"]:
        mapping = _mappings["usage_id_mappings"][usage_id].copy()

        # Debug: Log the mapping structure for usage_id 23 (DEBUG level)
        if str(usage_id) == "23":
            _LOGGER.debug("🔍 Usage_id 23 mapping structure: %s", list(mapping.keys()))
            _LOGGER.debug(
                "🔍 Checking for subtype_mapping: %s", ("subtype_mapping" in mapping)
            )

        # Check for dynamic subtype mapping based on device properties
        if "subtype_mapping" in mapping:
            _LOGGER.debug("✅ Found subtype_mapping in usage_id %s mapping", usage_id)
            _LOGGER.debug(
                "🔍 Evaluating dynamic subtype mapping for %s (%s) with usage_id=%s",
                periph_name,
                periph_id,
                usage_id,
            )

            # Try to find matching conditions
            matched = False
            for subtype_rule in mapping["subtype_mapping"]:
                conditions = subtype_rule.get("conditions", {})
                match = True

                # Check each condition (DEBUG level)
                for cond_key, cond_value in conditions.items():
                    device_value = device_data.get(cond_key)
                    _LOGGER.debug(
                        "🔍 Checking condition %s=%s (device has %s)",
                        cond_key,
                        cond_value,
                        device_value,
                    )
                    if device_value != cond_value:
                        _LOGGER.debug(
                            "❌ Condition failed: %s=%s != %s",
                            cond_key,
                            device_value,
                            cond_value,
                        )
                        match = False
                        break

                if match:
                    _LOGGER.info(
                        "✅ Matched subtype rule for %s (%s): %s",
                        periph_name,
                        periph_id,
                        conditions,
                    )
                    # Apply this subtype mapping
                    for key, value in subtype_rule.items():
                        if key != "conditions":
                            mapping[key] = value
                    matched = True
                    break

            if not matched and "default" in mapping:
                _LOGGER.debug(
                    "🔄 Using default mapping for %s (%s)", periph_name, periph_id
                )
                # Apply default mapping
                for key, value in mapping["default"].items():
                    mapping[key] = value

            # Clean up the subtype_mapping and default keys as they're not needed anymore
            mapping.pop("subtype_mapping", None)
            mapping.pop("default", None)

        # Special debug for device 1269454
        if periph_id == "1269454":
            _LOGGER.debug(
                "SPECIAL DEBUG: Device 1269454 - final mapping: usage_id=%s, ha_entity=%s, ha_subtype=%s",
                usage_id,
                mapping["ha_entity"],
                mapping["ha_subtype"],
            )

        # Special debug for RGBW children (1269455-1269458)
        if periph_id in ["1269455", "1269456", "1269457", "1269458"]:
            _LOGGER.debug(
                "🔍 SPECIAL DEBUG: RGBW child device %s - usage_id=%s, ha_entity=%s, ha_subtype=%s",
                periph_id,
                usage_id,
                mapping["ha_entity"],
                mapping["ha_subtype"],
            )
            _LOGGER.debug("🔍 Device data: %s", device_data)

            # Check if parent is RGBW device
            parent_id = device_data.get("parent_periph_id")
            if parent_id and all_devices and parent_id in all_devices:
                parent = all_devices[parent_id]
                _LOGGER.debug(
                    "🔍 Parent device %s: name=%s, usage_id=%s",
                    parent_id,
                    parent.get("name"),
                    parent.get("usage_id"),
                )

                # Check if parent is mapped as RGBW
                parent_mapping = map_device_to_ha_entity(
                    parent, all_devices, coordinator=coordinator
                )
                _LOGGER.debug(
                    "🔍 Parent mapping: %s:%s",
                    parent_mapping["ha_entity"],
                    parent_mapping["ha_subtype"],
                )

        # Apply the advanced rules when defined
        if "advanced_rules" in mapping:
            for rule_name in mapping["advanced_rules"]:
                if _mappings and rule_name in _mappings["advanced_rules"]:
                    rule_config = _mappings["advanced_rules"][rule_name]
                    advanced_rule_result = rule_config["condition"](
                        device_data, all_devices or {}
                    )

                    # Special debug for device 1269454
                    if periph_id == "1269454":
                        _LOGGER.debug(
                            "🔍 Advanced rule '%s' for usage_id mapping: %s",
                            rule_name,
                            advanced_rule_result,
                        )

                    if advanced_rule_result:
                        mapping.update(
                            {
                                "ha_entity": rule_config["mapping"]["ha_entity"],
                                "ha_subtype": rule_config["mapping"]["ha_subtype"],
                                "justification": f"Advanced rule {rule_name}: {rule_config['mapping']['justification']}",
                            }
                        )
                        _LOGGER.debug(
                            "🎯 Advanced rule applied: %s (%s) → %s:%s",
                            periph_name,
                            periph_id,
                            mapping["ha_entity"],
                            mapping["ha_subtype"],
                        )
                        break

        _LOGGER.debug(
            "Usage ID mapping: %s (%s) → %s:%s",
            periph_name,
            periph_id,
            mapping["ha_entity"],
            mapping["ha_subtype"],
        )

        # Special debug for device 1269454
        if periph_id == "1269454":
            _LOGGER.debug(
                "🔍 FINAL mapping decision for device 1269454: %s:%s",
                mapping["ha_entity"],
                mapping["ha_subtype"],
            )
            _LOGGER.debug("🔍 Justification: %s", mapping["justification"])

        # Bug 108: the standard usage_id path used to return the mapping
        # without _create_mapping, so it never reached the mapping registry
        # - the coherence identity showed unknown for every standard-mapped
        # peripheral. Route through _create_mapping to register it.
        return _create_mapping(
            mapping,
            periph_name,
            periph_id,
            usage_id,
            "🎯",
            device_data,
            registry_entry_id,
            by_user=_by_user(_mappings, "usage_id_mappings", usage_id),
        )

    # Priority 4: Name-based detection (YAML patterns)
    name_lower = device_data["name"].lower()

    # Check YAML name patterns first
    for pattern in _mappings.get("name_patterns", NAME_PATTERNS):
        if re.search(pattern["pattern"], name_lower, re.IGNORECASE):
            mapping = {
                "ha_entity": pattern["ha_entity"],
                "ha_subtype": pattern["ha_subtype"],
                "justification": f"Name pattern match: {pattern['pattern']}",
                "device_class": pattern.get("device_class"),
                "icon": pattern.get("icon"),
            }
            _LOGGER.debug(
                "🎯 Name pattern matched: %s (%s) → %s:%s (pattern: %s)",
                periph_name,
                periph_id,
                mapping["ha_entity"],
                mapping["ha_subtype"],
                pattern["pattern"],
            )
            # Bug 108: same registry hole as the usage_id path - the name
            # pattern mapping must be registered too.
            return _create_mapping(
                mapping,
                periph_name,
                periph_id,
                "name-pattern",
                "🎯",
                device_data,
                registry_entry_id,
                by_user=_by_user(_mappings, "name_patterns", pattern["pattern"]),
            )

    # Legacy name detection (can be removed in future)
    if "message" in name_lower and "box" in name_lower:
        return _create_mapping(
            {
                "ha_entity": "sensor",
                "ha_subtype": "text",
                "justification": f"Message box: {device_data['name']}",
            },
            periph_name,
            periph_id,
            "message",
            "📝",
            device_data,
            registry_entry_id,
        )

    # Priority 5: Default mapping (YAML fallback)
    try:
        # Try to get YAML config via coordinator if available (uses cached async-loaded config)
        if coordinator is not None and hasattr(coordinator, "get_yaml_config_sync"):
            yaml_config = coordinator.get_yaml_config_sync()
        else:
            # Fallback to synchronous loading (during initialization)
            yaml_config = load_yaml_mappings()  # Sync loading
        if yaml_config and "default_mapping" in yaml_config:
            default_config = yaml_config["default_mapping"]
            mapping = {
                "ha_entity": default_config["ha_entity"],
                "ha_subtype": default_config["ha_subtype"],
                "justification": default_config["justification"],
                "device_class": default_config.get("device_class"),
                "icon": default_config.get("icon"),
            }
        else:
            mapping = {
                "ha_entity": default_ha_entity,
                "ha_subtype": "unknown",
                "justification": "No matching rule found",
            }
    except Exception as e:
        _LOGGER.error("Failed to load default mapping from YAML: %s", e)
        mapping = {
            "ha_entity": default_ha_entity,
            "ha_subtype": "unknown",
            "justification": "No matching rule found",
        }

    # Special debug for device 1269454 if it reaches default mapping
    if periph_id == "1269454":
        _LOGGER.error("❌ CRITICAL: Device 1269454 reached default mapping!")
        _LOGGER.error(
            "❌ This means RGBW detection failed - device will be wrongly mapped"
        )
        _LOGGER.error(
            "❌ Final mapping: %s:%s", mapping["ha_entity"], mapping["ha_subtype"]
        )
        _LOGGER.error("❌ Device data: %s", device_data)

    ignored = periph_id in getattr(coordinator, "ignored_peripherals", ())
    (_LOGGER.debug if ignored else _LOGGER.warning)(
        "❓ Unknown device: %s (%s) → %s:%s. Data: %s",
        periph_name,
        periph_id,
        mapping["ha_entity"],
        mapping["ha_subtype"],
        device_data,
    )
    # Bug 108: same registry hole - the default fallback mapping must be
    # registered (the unknown-device warning above already covers logging).
    return _create_mapping(
        mapping, periph_name, periph_id, "default", "🎯", device_data, registry_entry_id
    )

    async def async_set_value(self, value: str) -> dict | None:
        """Set the value of the peripheral using the eedomus service.

        Args:
            value: The value to set (string representation)

        Returns:
            The response from the service call, or None if service not available
        """
        try:
            # Call the eedomus.set_value service
            # Note: return_response=False because the service doesn't return responses
            return await self.hass.services.async_call(
                DOMAIN,
                "set_value",
                {
                    "device_id": self._periph_id,
                    "value": value,
                },
                blocking=True,
                return_response=False,
            )
        except Exception as e:
            _LOGGER.error(
                "Failed to set value for %s (periph_id=%s) to %s: %s",
                self._log_name,
                self._periph_id,
                value,
                e,
            )
            return None


def _by_user(mappings, kind: str, key) -> bool:
    """Tell whether a mapping comes from the custom mapping of the user."""
    sources = (mappings or {}).get("custom_sources") or {}
    return key is not None and str(key) in (sources.get(kind) or ())


def _create_mapping(
    mapping_config,
    periph_name,
    periph_id,
    context,
    emoji="🎯",
    device_data=None,
    entry_id=None,
    *,
    by_user=False,
):
    """Create a standardized mapping with appropriate logging.

    Helper function that processes mapping configuration and generates consistent
    logging output for device mapping decisions. Tracks the reasoning behind each mapping.

    Args:
        mapping_config: Mapping configuration (can be direct mapping or rule with mapping section)
        periph_name: Device name for logging
        periph_id: Device ID for logging
        context: Context description for logging
        emoji: Log level indicator
        device_data: Optional device data for additional debugging
        entry_id: Config entry id that produced the mapping - feeds the
            registry lifecycle (prune_mapping_registry drops a reload's
            stale registrations per entry)
        by_user: The mapping comes from the custom mapping of the user

    Returns:
        Dictionary with standardized mapping including justification
    """
    # mapping_config can be either the 'mapping' section directly or the full rule
    if isinstance(mapping_config, dict) and "mapping" in mapping_config:
        mapping = mapping_config["mapping"]
        justification = mapping_config.get("justification", "No justification provided")
    else:
        mapping = mapping_config
        justification = "No justification provided"
    # A rule shares its mapping with every peripheral it matches
    mapping = dict(mapping)
    if by_user:
        mapping[MAPPED_BY_USER] = True

    # Add the justification to the mapping
    if "justification" not in mapping:
        mapping["justification"] = justification

    # Log the mapping decision
    log_method = _LOGGER.info if emoji != "❓" else _LOGGER.warning
    log_method(
        "%s %s mapping: %s (%s) → %s:%s",
        emoji,
        context,
        periph_name,
        periph_id,
        mapping["ha_entity"],
        mapping["ha_subtype"],
    )

    # Debug logging to track the mapping process
    _LOGGER.debug(
        "Mapping decision details for %s (%s): method=%s, result=%s:%s, justification=%s",
        periph_name,
        periph_id,
        context,
        mapping["ha_entity"],
        mapping["ha_subtype"],
        mapping["justification"],
    )

    # Store the mapping in the global registry
    register_device_mapping(mapping, periph_name, periph_id, device_data, entry_id)

    return mapping
