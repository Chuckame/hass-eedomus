"""Unit tests of the selector of peripherals (peripheral_selector.py)."""

from types import SimpleNamespace

import pytest

from custom_components.eedomus.const import COORDINATOR, DOMAIN
from custom_components.eedomus.peripheral_selector import (
    entry_peripherals,
    peripheral_options,
)

pytestmark = pytest.mark.unit

ENTRY = SimpleNamespace(entry_id="entry")


def test_options_are_sorted_by_room_then_name():
    peripherals = {
        "1": {"name": "spots", "room_name": "Kitchen"},
        "2": {"name": "Ceiling", "room_name": "Kitchen"},
        "3": {"name": "Zebra", "room_name": "Étage"},
        "4": {"name": "Attic", "room_name": ""},
        "5": {"name": None, "room_name": "Kitchen"},
    }
    assert peripheral_options(peripherals, ["1", "9", "8"]) == [
        {"value": "4", "label": "Attic — 4"},
        {"value": "3", "label": "Zebra — Étage — 3"},
        {"value": "5", "label": "Kitchen — 5"},
        {"value": "2", "label": "Ceiling — Kitchen — 2"},
        {"value": "1", "label": "spots — Kitchen — 1"},
        # Selected, but no longer returned by the box
        {"value": "8", "label": "8"},
        {"value": "9", "label": "9"},
    ]


def test_entry_peripherals():
    data = {"1": {"ha_entity": "light"}, "2": {"ha_entity": "cover"}, "3": {}}
    hass = SimpleNamespace(
        data={DOMAIN: {"entry": {COORDINATOR: SimpleNamespace(data=data)}}}
    )
    assert entry_peripherals(hass, ENTRY, ("light", "switch")) == {"1": data["1"]}


@pytest.mark.parametrize(
    "data",
    [
        {},
        {DOMAIN: {}},
        {DOMAIN: {"entry": {}}},
        {DOMAIN: {"entry": {COORDINATOR: SimpleNamespace(data=None)}}},
        {DOMAIN: {"entry": {COORDINATOR: SimpleNamespace(data={"success": 1})}}},
    ],
)
def test_entry_peripherals_without_data(data):
    assert entry_peripherals(SimpleNamespace(data=data), ENTRY, ("light",)) == {}
