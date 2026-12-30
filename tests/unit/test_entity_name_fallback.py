"""Unit tests for the entity names and their translated fallback (CAP-2, 3.4).

EedomusEntity must point its name at the native translation grammar
(entity.<domain>.<translation_key>.name) ONLY when the peripheral name is
absent or blank, and re-evaluate that state on every coordinator refresh
so a late-arriving real name replaces the translated fallback. Home
Assistant puts the device name in front (has_entity_name): the entity the
device is named after has no name of its own.
"""

from types import SimpleNamespace

import pytest

from custom_components.eedomus.entity import (
    EedomusEntity,
    device_name,
    periph_name,
    strip_device_name,
)

pytestmark = pytest.mark.unit


def make_coordinator(periphs=None):
    """Coordinator stub exposing .data like the real DataUpdateCoordinator."""
    return SimpleNamespace(
        data=periphs if periphs is not None else {},
        config_entry=SimpleNamespace(entry_id="entry_1"),
    )


class TestNameFallback:
    def test_named_peripheral_gets_no_translation(self):
        """A real name wins: no translation_key, the device name is enough."""
        coordinator = make_coordinator({"100": {"name": "Salon"}})
        entity = EedomusEntity(coordinator, "100")

        assert entity._attr_name is None
        assert entity._attr_translation_key is None
        assert entity._attr_translation_placeholders is None
        assert entity._attr_has_entity_name is True

    def test_missing_name_sets_unknown_device_translation(self):
        """No name: translated fallback via the native entity grammar."""
        coordinator = make_coordinator({"100": {}})
        entity = EedomusEntity(coordinator, "100")

        assert not hasattr(entity, "_attr_name")
        assert entity._attr_translation_key == "unknown_device"
        assert entity._attr_translation_placeholders == {"periph_id": "100"}
        assert entity._attr_has_entity_name is True

    def test_blank_name_sets_unknown_device_translation(self):
        """A blank name (falsy after strip) is treated as unnamed."""
        coordinator = make_coordinator({"100": {"name": "   "}})
        entity = EedomusEntity(coordinator, "100")

        assert not hasattr(entity, "_attr_name")
        assert entity._attr_translation_key == "unknown_device"
        assert entity._attr_translation_placeholders == {"periph_id": "100"}

    def test_missing_periph_data_sets_unknown_device_translation(self):
        """No coordinator data at all: the fallback still translates."""
        coordinator = make_coordinator({})
        entity = EedomusEntity(coordinator, "100")

        assert entity._attr_translation_key == "unknown_device"
        assert entity._attr_translation_placeholders == {"periph_id": "100"}
        assert entity._parent_id is None

    def test_parent_peripheral_sets_unknown_parent_translation(self):
        """A nameless peripheral referenced as parent gets unknown_parent."""
        coordinator = make_coordinator(
            {
                "200": {},
                "100": {"parent_periph_id": "200"},
            }
        )
        entity = EedomusEntity(coordinator, "200")

        assert entity._attr_translation_key == "unknown_parent"
        assert entity._attr_translation_placeholders == {"parent_id": "200"}

    def test_late_arriving_name_replaces_the_fallback(self):
        """Coordinator refresh: the real name replaces the translation."""
        coordinator = make_coordinator({"100": {}})
        entity = EedomusEntity(coordinator, "100")
        assert entity._attr_translation_key == "unknown_device"

        coordinator.data["100"] = {"name": "Salon"}
        entity._handle_coordinator_update()

        assert entity._attr_name is None
        assert entity._attr_translation_key is None
        assert entity._attr_translation_placeholders is None
        assert entity._attr_has_entity_name is True

    def test_late_blank_name_restores_the_fallback(self):
        """Refresh to a blank name re-points the name at the translation."""
        coordinator = make_coordinator({"100": {"name": "Salon"}})
        entity = EedomusEntity(coordinator, "100")

        coordinator.data["100"] = {"name": " "}
        entity._handle_coordinator_update()

        assert not hasattr(entity, "_attr_name")
        assert entity._attr_translation_key == "unknown_device"
        assert entity._attr_translation_placeholders == {"periph_id": "100"}

    def test_suffix_replaces_the_fallback(self):
        """An entity about something else is named after it, even unnamed."""

        class Battery(EedomusEntity):
            _name_suffix = "Battery"

        coordinator = make_coordinator({"100": {}})
        entity = Battery(coordinator, "100")
        assert entity._attr_name == "Battery"
        assert entity._attr_translation_key is None

    def test_child_follows_its_name_and_the_device_name(self):
        """A child loses the device name, whichever of the two changes."""
        coordinator = make_coordinator(
            {
                "200": {"name": "Relay"},
                "100": {"name": "Relay - Gate", "parent_periph_id": "200"},
            }
        )
        entity = EedomusEntity(coordinator, "100")
        assert entity._attr_name == "Gate"

        coordinator.data["200"]["name"] = "Module"
        entity._handle_coordinator_update()
        assert entity._attr_name == "Relay - Gate"

    def test_child_loses_the_room_then_the_device_name(self):
        """The room the box adds to both names does not hide the device name."""
        coordinator = make_coordinator(
            {
                "200": {"name": "Relay Garage", "room_name": "Garage"},
                "100": {
                    "name": "Relay channel 1 Garage",
                    "room_name": "Garage",
                    "parent_periph_id": "200",
                },
            }
        )
        assert device_name(coordinator.data, "200") == "Relay"
        assert EedomusEntity(coordinator, "100")._attr_name == "Channel 1"


@pytest.mark.parametrize(
    ("name", "room", "expected"),
    [
        ("Spots Kitchen", "Kitchen", "Spots"),
        ("Meter Kitchen 2", "Kitchen", "Meter 2"),
        ("Shelf  Kitchen", "Kitchen", "Shelf"),
        ("Leak Kitchen Kitchen", "Kitchen", "Leak Kitchen"),
        ("Season [Invisible]", "[Invisible]", "Season"),
        ("Slats [Invisible] 3", "[Invisible]", "Slats 3"),
        ("Kitchen", "Kitchen", "Kitchen"),
        ("Kitchen 2", "Kitchen", "Kitchen 2"),
        ("Minikitchen", "kitchen", "Minikitchen"),
        ("Kitchen spots", "Kitchen", "Kitchen spots"),
        ("Network", "N/R", "Network"),
        ("Spots", "", "Spots"),
        ("Spots", None, "Spots"),
        (12, "Kitchen", "12"),
        (None, "Kitchen", ""),
    ],
)
def test_periph_name_without_its_room(name, room, expected):
    """Only the room name the box adds at the end is removed."""
    assert periph_name({"name": name, "room_name": room}) == expected


@pytest.mark.parametrize(
    ("name", "device", "expected"),
    [
        ("Relay channel 1", "Relay", "Channel 1"),
        ("Relay eCO2 level", "Relay", "eCO2 level"),
        ("RELAY: Gate", "Relay", "Gate"),
        ("Relays", "Relay", "Relays"),
        ("Gate", "Relay", "Gate"),
        ("Relay", "Relay", ""),
        ("Gate", "", "Gate"),
    ],
)
def test_strip_device_name(name, device, expected):
    """Only a whole device name at the start is removed."""
    assert strip_device_name(name, device) == expected
