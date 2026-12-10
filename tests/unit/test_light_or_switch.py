"""Unit tests of the choice between light and switch (light_or_switch.py)."""

from types import SimpleNamespace

import pytest

from custom_components.eedomus import light_or_switch
from custom_components.eedomus.light_or_switch import (
    CHOSEN_KEY,
    apply_light_or_switch,
    can_dim,
    choose_domain,
)
from custom_components.eedomus.mapping_registry import (
    clear_mapping_registry,
    get_mapping_registry,
)

pytestmark = pytest.mark.unit

# A real double relay; its second channel has no SUPPORTED_CLASSES
DOUBLE_RELAY_CLASSES = "114,134,112,133,142,96,37,39,122,115,239,37,96"


def _values(*values):
    return [{"value": value, "description": str(value)} for value in values]


ON_OFF = {"value_type": "list", "values": _values("0", "100")}


@pytest.mark.parametrize(
    ("periph", "expected"),
    [
        # Nothing known
        ({}, False),
        ({"SUPPORTED_CLASSES": None, "values": None}, False),
        ({"value_type": "list"}, False),
        ({"value_type": "string"}, False),
        # Z-Wave classes
        ({"SUPPORTED_CLASSES": "114,134,38"}, True),
        ({"SUPPORTED_CLASSES": "94:2, 38:1"}, True),
        ({"SUPPORTED_CLASSES": "37,38"}, True),
        ({"SUPPORTED_CLASSES": 38}, True),
        ({"SUPPORTED_CLASSES": "38", **ON_OFF}, True),
        ({"SUPPORTED_CLASSES": "94:2,37:1"}, False),
        ({"SUPPORTED_CLASSES": "138,94:38,380"}, False),
        ({"SUPPORTED_CLASSES": DOUBLE_RELAY_CLASSES}, False),
        # Values
        (ON_OFF, False),
        ({"values": _values("-3", "-2", "0", "100")}, False),
        ({"values": _values("0", "50", "100")}, True),
        ({"values": _values("0", "0.5")}, True),
        ({"values": _values(0, 30)}, True),
        ({"values": _values("", None, "on", "nan", "255,0,0", "200")}, False),
        ({"values": ["50", None]}, False),
        ({"SUPPORTED_CLASSES": "37", "values": _values("0", "50")}, True),
        # Type of the value
        ({"value_type": "float"}, True),
        ({"value_type": "float", "values": []}, True),
        ({"value_type": "float", "values": _values("0", "100")}, False),
        ({"value_type": "float", "SUPPORTED_CLASSES": "37"}, False),
    ],
)
def test_can_dim(periph, expected):
    assert can_dim(periph) is expected


LIGHT = {"ha_entity": "light", "ha_subtype": "dimmable"}
SWITCH = {"ha_entity": "switch", "ha_subtype": ""}
RGBW = {"ha_entity": "light", "ha_subtype": "rgbw"}


@pytest.mark.parametrize(
    ("periph", "parent", "options", "expected"),
    [
        # Default options: the mapping stands
        (LIGHT | ON_OFF, {}, {}, "light"),
        (SWITCH, {}, {}, "switch"),
        # relays_as_switch
        (LIGHT | ON_OFF, {}, {"relays_as_switch": True}, "switch"),
        (LIGHT, {}, {"relays_as_switch": True}, "switch"),
        (LIGHT | {"ha_subtype": None}, {}, {"relays_as_switch": True}, "switch"),
        (LIGHT, {"ha_subtype": None}, {"relays_as_switch": True}, "switch"),
        (LIGHT | ON_OFF, LIGHT, {"relays_as_switch": True}, "switch"),
        (LIGHT | {"value_type": "float"}, {}, {"relays_as_switch": True}, "light"),
        (SWITCH | {"value_type": "float"}, {}, {"relays_as_switch": True}, "switch"),
        # Colors
        (RGBW | ON_OFF, {}, {"relays_as_switch": True}, "light"),
        (LIGHT | ON_OFF, RGBW, {"relays_as_switch": True}, "light"),
        (
            LIGHT | ON_OFF | {"ha_subtype": "color_temp"},
            {},
            {"relays_as_switch": True},
            "light",
        ),
        # Overrides win over everything
        (SWITCH, {}, {"force_light": {"1"}}, "light"),
        (LIGHT, {}, {"force_switch": {"1"}}, "switch"),
        (RGBW, {}, {"force_switch": {"1"}}, "switch"),
        (LIGHT, RGBW, {"force_switch": {"1"}}, "switch"),
        (LIGHT, {}, {"relays_as_switch": True, "force_light": {"1"}}, "light"),
        (LIGHT, {}, {"force_light": {"2"}, "force_switch": {"3"}}, "light"),
        # Only lights and switches are concerned
        (
            {"ha_entity": "sensor"},
            {},
            {"relays_as_switch": True, "force_light": {"1"}, "force_switch": {"1"}},
            "sensor",
        ),
        ({}, {}, {"force_light": {"1"}}, None),
    ],
)
def test_choose_domain(periph, parent, options, expected):
    assert choose_domain("1", periph, parent, **options) == expected


class TestApply:
    @pytest.fixture(autouse=True)
    def mapping_registry(self):
        """Start from, and leave, an empty mapping registry."""
        clear_mapping_registry()
        yield
        clear_mapping_registry()

    @staticmethod
    def _periph(periph_id, mapping, **fields):
        return {"periph_id": periph_id, "name": f"P{periph_id}", **mapping, **fields}

    @staticmethod
    def _apply(data, complete=True, **options):
        entry = SimpleNamespace(entry_id="entry", options=options, data={})
        apply_light_or_switch(None, entry, data, complete)

    def test_default_options_change_nothing(self):
        data = {"1": self._periph("1", LIGHT, **ON_OFF), "2": self._periph("2", SWITCH)}
        before = {key: dict(periph) for key, periph in data.items()}
        self._apply(data)
        assert data == before
        assert get_mapping_registry() == []

    def test_changed_peripheral(self):
        """Its mapping is complete, with a string subtype, and registered."""
        data = {"1": self._periph("1", LIGHT, **ON_OFF)}
        self._apply(data, relays_as_switch=True)

        assert data["1"]["ha_entity"] == "switch"
        assert data["1"]["ha_subtype"] == ""
        assert data["1"][CHOSEN_KEY] is True
        (registered,) = get_mapping_registry()
        assert registered["periph_id"] == "1"
        assert registered["ha_entity"] == "switch"
        assert registered["entry_id"] == "entry"

    @pytest.mark.parametrize(
        ("fields", "subtype"), [(ON_OFF, ""), ({"value_type": "float"}, "dimmable")]
    )
    def test_subtype_of_a_forced_light(self, fields, subtype):
        data = {"1": self._periph("1", SWITCH, **fields)}
        self._apply(data, force_light=["1"])
        assert data["1"]["ha_entity"] == "light"
        assert data["1"]["ha_subtype"] == subtype

    @pytest.mark.parametrize("order", ["12", "21"])
    def test_channels_of_a_light(self, order):
        """A lighting channel is a light like its parent, unless forced."""
        periphs = {
            "1": self._periph("1", LIGHT, usage_id="1"),
            "2": self._periph("2", SWITCH, usage_id="1", parent_periph_id="1"),
        }
        data = {key: periphs[key] for key in order}
        self._apply(data)
        assert data["2"]["ha_entity"] == "light"
        assert data["2"]["ha_subtype"] == "brightness"

        self._apply(data, force_switch=["2"])
        assert data["1"]["ha_entity"] == "light"
        assert data["2"]["ha_entity"] == "switch"

    @pytest.mark.parametrize("order", ["12", "21"])
    def test_rgbw_channels_do_not_depend_on_the_order(self, order):
        """The channels stay lights even when their parent is made a switch."""
        periphs = {
            "1": self._periph("1", RGBW, usage_id="1"),
            "2": self._periph("2", LIGHT, usage_id="1", parent_periph_id="1"),
        }
        data = {key: periphs[key] for key in order}
        self._apply(data, relays_as_switch=True, force_switch=["1"])
        assert data["1"]["ha_entity"] == "switch"
        assert data["2"]["ha_entity"] == "light"

    def test_impossible_override(self, caplog):
        """Overrides that cannot apply are ignored, with a warning."""
        data = {"1": self._periph("1", {"ha_entity": "sensor", "ha_subtype": "text"})}
        self._apply(data, force_light=["1"], force_switch=["2"])
        assert data["1"]["ha_entity"] == "sensor"
        assert CHOSEN_KEY not in data["1"]
        assert "Peripheral 1 cannot be forced" in caplog.text
        assert "Peripheral 2 cannot be forced" in caplog.text

    def test_incomplete_answer(self, monkeypatch):
        """Without evidence, only the overrides change anything."""
        monkeypatch.setattr(
            light_or_switch,
            "_registered_domains",
            lambda *args: {"1": "switch", "2": "light", "3": "switch"},
        )
        data = {key: self._periph(key, LIGHT) for key in "1234"}
        self._apply(data, complete=False, relays_as_switch=True, force_light=["3"])
        assert {key: periph["ha_entity"] for key, periph in data.items()} == {
            "1": "switch",
            "2": "light",
            "3": "light",
            "4": "light",
        }
