"""Unit tests of the sensors exposed as binary sensors (sensor_or_binary.py)."""

from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from custom_components.eedomus.device_mapping import merge_yaml_mappings
from custom_components.eedomus.entity import MAPPED_BY_USER, map_device_to_ha_entity
from custom_components.eedomus.mapping_registry import (
    clear_mapping_registry,
    get_mapping_registry,
)
from custom_components.eedomus.sensor_or_binary import (
    CHOSEN_KEY,
    DETECTOR_KEY,
    apply_binary_sensors,
    choices,
    is_binary_detector,
    is_event,
)

pytestmark = pytest.mark.unit


def _values(*values):
    return [{"value": value, "description": f"text {value}"} for value in values]


OFF_ON = {"value_type": "list", "values": _values("0", "100")}
BINARY = {**OFF_ON, "GENERIC": "20"}


@pytest.mark.parametrize(
    "periph",
    [
        BINARY,
        {**BINARY, "GENERIC": " 20 "},
        {**OFF_ON, "SUPPORTED_CLASSES": "128,48,113"},
        {**OFF_ON, "SUPPORTED_CLASSES": "94:2, 48:1"},
        {**OFF_ON, "GENERIC": "A1", "SUPPORTED_CLASSES": 48},
        {**BINARY, "values": _values("100", "0")},
        {**BINARY, "values": _values(0, "100.0")},
        {**BINARY, "value_type": "LIST"},
        # A notification sensor
        {**OFF_ON, "GENERIC": "7"},
        # Other values are events
        {**BINARY, "values": _values("0", "50", "100")},
        {**BINARY, "values": _values("0", "100", "-9999")},
        {**BINARY, "values": _values("0", "50", "60", "100")},
        {**BINARY, "GENERIC": "", "SUPPORTED_CLASSES": "48"}
        | {"values": _values("0", "50", "100")},
        # Its values were deleted on the box
        {**BINARY, "values": []},
        {**BINARY, "values": None},
    ],
)
def test_binary_detector(periph):
    """A Z-Wave detector whose values include 0 and 100."""
    assert is_binary_detector(periph)


@pytest.mark.parametrize(
    "periph",
    [
        {},
        OFF_ON,
        # Generic type 0x10 (binary switch), 0x21 (multilevel sensor), or 20
        # read as decimal (0x14)
        {**OFF_ON, "GENERIC": "10"},
        {**OFF_ON, "GENERIC": "21"},
        {**OFF_ON, "GENERIC": "14"},
        {**OFF_ON, "GENERIC": "0x14"},
        {**OFF_ON, "SUPPORTED_CLASSES": "148,480,49"},
        {**OFF_ON, "SUPPORTED_CLASSES": "49:48"},
        # The child of a multi-sensor: no identity of its own
        {**OFF_ON, "GENERIC": "", "SUPPORTED_CLASSES": "", "parent_periph_id": "1"},
        {**BINARY, "value_type": "float", "values": []},
        {**BINARY, "value_type": None},
        {**BINARY, "values": _values("0", "1")},
        # A module of another type: its other values may be levels
        {**OFF_ON, "GENERIC": "11", "SUPPORTED_CLASSES": "38,48"}
        | {"values": _values("0", "50", "100")},
        {**BINARY, "values": _values("0", "50")},
        {**BINARY, "values": _values("0")},
        {**BINARY, "values": _values("0", "0")},
        {**BINARY, "values": ["0", "100"]},
        {**BINARY, "GENERIC": "10", "SUPPORTED_CLASSES": "37,48", "values": []},
        {**BINARY, "GENERIC": "", "values": []},
    ],
)
def test_not_a_binary_detector(periph):
    """Anything else is not one."""
    assert not is_binary_detector(periph)


WITH_EVENTS = {"value_type": "list", "values": _values("0", "50", "100")}
DETECTOR = {**WITH_EVENTS, DETECTOR_KEY: True}
MOTION = {**WITH_EVENTS, "ha_subtype": "motion"}


@pytest.mark.parametrize(
    ("periph", "value", "expected"),
    [
        (DETECTOR, "50", True),
        (DETECTOR, "0", False),
        (DETECTOR, "100", False),
        (DETECTOR, "", False),
        (DETECTOR, None, False),
        # Hidden on the box, so maybe not listed
        (DETECTOR, "60", True),
        (MOTION, "50", True),
        (MOTION, "100", False),
        # Deleted on the box, or not returned
        ({DETECTOR_KEY: True}, "50", True),
        ({"ha_subtype": "motion", "values": []}, "50", True),
        # Another meaning of on
        ({**MOTION, "values": _values("0", "1")}, "1", False),
        # Any value is worth an alert, or forced by the user: on if not 0
        ({**WITH_EVENTS, "ha_subtype": "smoke"}, "50", False),
        ({**WITH_EVENTS, DETECTOR_KEY: False}, "50", False),
    ],
)
def test_event(periph, value, expected):
    """A value of a detector, neither 0 nor 100."""
    assert is_event({**periph, "last_value": value}) is expected


class TestApply:
    """apply_binary_sensors."""

    @staticmethod
    def _apply(data, complete=True, **options):
        entry = SimpleNamespace(entry_id="01TEST", options=options, data={})
        clear_mapping_registry()
        apply_binary_sensors(None, entry, data, complete=complete)
        return {key: (p["ha_entity"], p["ha_subtype"]) for key, p in data.items()}

    def test_detected(self):
        """Only the sensors; not the actuators nor what the user mapped."""
        data = {
            "1": {**BINARY, "ha_entity": "sensor", "ha_subtype": "unknown"},
            "2": {**BINARY, "ha_entity": "cover", "ha_subtype": "shutter"},
            "3": {**BINARY, "ha_entity": "switch", "ha_subtype": ""},
            "4": {**BINARY, "ha_entity": "sensor", "ha_subtype": "x"}
            | {MAPPED_BY_USER: True},
            "5": {**OFF_ON, "ha_entity": "sensor", "ha_subtype": "unknown"},
            "6": {**BINARY, "ha_entity": "text_sensor", "ha_subtype": ""},
            "7": {**BINARY, "ha_entity": "binary_sensor", "ha_subtype": "motion"},
        }
        assert self._apply(data) == {
            "1": ("binary_sensor", ""),
            "2": ("cover", "shutter"),
            "3": ("switch", ""),
            "4": ("sensor", "x"),
            "5": ("sensor", "unknown"),
            "6": ("text_sensor", ""),
            "7": ("binary_sensor", "motion"),
        }
        assert data["1"][CHOSEN_KEY] is True
        assert data["1"][DETECTOR_KEY] is True
        assert CHOSEN_KEY not in data["7"]
        # The panel reads the last registration
        (registered,) = get_mapping_registry()
        assert (registered["periph_id"], registered["ha_entity"]) == (
            "1",
            "binary_sensor",
        )
        assert registered["entry_id"] == "01TEST"

    def test_without_values(self):
        """Deleted on the box; but not when the box did not return them."""
        sensor = {**BINARY, "values": [], "ha_entity": "sensor", "ha_subtype": "x"}
        assert self._apply({"1": dict(sensor)}) == {"1": ("binary_sensor", "")}
        data = {"1": dict(sensor)}
        with patch(
            "custom_components.eedomus.sensor_or_binary._registered_binary_sensors",
            return_value=set(),
        ):
            assert self._apply(data, complete=False) == {"1": ("sensor", "x")}

    def test_forced(self, caplog):
        """Any sensor, even one the user mapped; nothing else."""
        temperature = {"value_type": "float", "ha_entity": "sensor", "ha_subtype": "t"}
        data = {
            "1": dict(temperature),
            "2": dict(temperature) | {MAPPED_BY_USER: True},
            "3": {**OFF_ON, "ha_entity": "light", "ha_subtype": ""},
            "4": dict(temperature),
        }
        result = self._apply(data, force_binary_sensor=["1", "2", "3", "42"])
        assert result == {
            "1": ("binary_sensor", ""),
            "2": ("binary_sensor", ""),
            "3": ("light", ""),
            "4": ("sensor", "t"),
        }
        assert data["1"][DETECTOR_KEY] is False
        assert "Peripheral 3 cannot be forced to a binary sensor" in caplog.text
        assert "Peripheral 42 cannot be forced" in caplog.text
        assert "Peripheral 1 cannot" not in caplog.text

    def test_choices(self):
        """The sensors, and those made binary sensors here."""
        data = {
            "1": {"ha_entity": "sensor"},
            "2": {"ha_entity": "binary_sensor", CHOSEN_KEY: True},
            "3": {"ha_entity": "binary_sensor"},
            "4": {"ha_entity": "light"},
            "5": "not a peripheral",
        }
        assert list(choices(data)) == ["1", "2"]


class TestMappedByUser:
    """The mappings of the custom mapping are told from the others."""

    DEFAULT = {
        "usage_id_mappings": {"7": {"ha_entity": "sensor", "ha_subtype": "t"}},
        "advanced_rules": [
            {
                "name": "default_rule",
                "conditions": [{"usage_id": "60"}],
                "mapping": {"ha_entity": "sensor", "ha_subtype": ""},
            }
        ],
        "name_patterns": [],
    }
    CUSTOM = {
        "custom_usage_id_mappings": {
            "50": {"ha_entity": "sensor", "ha_subtype": ""},
        },
        "custom_specific_device_mappings": {
            "2000002": {"ha_entity": "sensor", "ha_subtype": ""},
        },
        "custom_rules": [
            {
                "name": "my_rule",
                "conditions": [{"usage_id": "51"}],
                "mapping": {"ha_entity": "sensor", "ha_subtype": ""},
            }
        ],
        "custom_name_patterns": [
            {"pattern": "^contact", "ha_entity": "sensor", "ha_subtype": ""},
        ],
    }

    def _merge(self):
        # The merge changes its arguments
        return merge_yaml_mappings(deepcopy(self.DEFAULT), deepcopy(self.CUSTOM))

    def _map(self, periph_id, usage_id, name="Sensor", merged=None):
        merged = merged or self._merge()
        coordinator = SimpleNamespace(
            config_entry=SimpleNamespace(entry_id="01TEST"),
            get_yaml_config_sync=lambda: merged,
        )
        device = {"periph_id": periph_id, "name": name, "usage_id": usage_id}
        return map_device_to_ha_entity(
            device, {periph_id: device}, coordinator=coordinator
        )

    @pytest.mark.parametrize(
        ("periph_id", "usage_id", "name"),
        [
            ("2000001", "50", "Sensor"),
            ("2000002", "7", "Sensor"),
            ("2000003", "51", "Sensor"),
            ("2000004", "99", "Contact shed"),
        ],
    )
    def test_by_user(self, periph_id, usage_id, name):
        """Usage, peripheral, rule and name pattern of the user."""
        assert self._map(periph_id, usage_id, name).get(MAPPED_BY_USER) is True

    @pytest.mark.parametrize(
        ("periph_id", "usage_id"),
        [("2000005", "7"), ("2000006", "60"), ("2000007", "99")],
    )
    def test_by_default(self, periph_id, usage_id):
        """Usage, rule and fallback of the integration."""
        assert MAPPED_BY_USER not in self._map(periph_id, usage_id)

    def test_rule_mapping_not_shared(self):
        """A change to one result does not reach the rule itself."""
        merged = self._merge()
        mapping = self._map("2000003", "51", merged=merged)
        mapping["ha_entity"] = "light"
        assert self._map("2000008", "51", merged=merged)["ha_entity"] == "sensor"
        rule = merged["advanced_rules_dict"]["my_rule"]["mapping"]
        assert MAPPED_BY_USER not in rule
