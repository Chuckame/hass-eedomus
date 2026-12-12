"""Unit tests of the peripherals ignored by the user, in the coordinator."""

import asyncio
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.eedomus.coordinator import (
    EedomusDataUpdateCoordinator,
    included_with_children,
)
from custom_components.eedomus.mapping_registry import (
    clear_mapping_registry,
    get_mapping_registry,
    register_device_mapping,
)

pytestmark = pytest.mark.unit

ENTRY_ID = "entry"
LAMP = "9"
CHANNELS = ("98", "99", "100", "101")  # in numeric order
METER = "102"


@pytest.fixture(autouse=True)
def registry():
    clear_mapping_registry()
    yield
    clear_mapping_registry()


def _coordinator(*ignored):
    coordinator = EedomusDataUpdateCoordinator(hass=MagicMock(), client=AsyncMock())
    coordinator.config_entry = SimpleNamespace(entry_id=ENTRY_ID)
    coordinator.ignored_peripherals = frozenset(ignored)
    return coordinator


def _strip():
    """Return a RGBW light with a meter, and its relations."""
    data = {LAMP: {"name": "Strip", "ha_entity": "light", "ha_subtype": "rgbw"}}
    for channel in CHANNELS:
        data[channel] = {"ha_entity": "light", "ha_subtype": "brightness"}
    data[METER] = {"ha_entity": "sensor", "ha_subtype": "energy"}
    return data, {LAMP: [METER, *CHANNELS]}


@pytest.mark.parametrize(
    ("ignored", "subtype"),
    [
        ((), "rgbw"),
        ((METER,), "rgbw"),
        # Four children are left, but not the right ones
        (("98",), "dimmable"),
        (("101",), "dimmable"),
        (CHANNELS, "dimmable"),
    ],
)
def test_rgbw_light_with_ignored_children(ignored, subtype):
    coordinator = _coordinator(*ignored)
    data, children = _strip()

    coordinator._drop_ignored_peripherals(data, children)

    assert set(data) == {LAMP, METER, *CHANNELS} - set(ignored)
    assert set(coordinator.ignored_data) == set(ignored)
    assert data[LAMP]["ha_entity"] == "light"
    assert data[LAMP]["ha_subtype"] == subtype
    registered = [(m["periph_id"], m["ha_subtype"]) for m in get_mapping_registry()]
    assert registered == ([] if subtype == "rgbw" else [(LAMP, "dimmable")])


def test_ignored_rgbw_light():
    """Its channels stay what they are."""
    data, children = _strip()
    expected = {key: dict(periph) for key, periph in data.items() if key != LAMP}

    _coordinator(LAMP)._drop_ignored_peripherals(data, children)

    assert data == expected


def test_mapping_registry():
    """Only the ignored peripherals of this box leave the registry."""
    mapping = {"ha_entity": "light", "ha_subtype": ""}
    for periph_id, entry_id in (("1", ENTRY_ID), ("2", ENTRY_ID), ("1", "other")):
        register_device_mapping(mapping, "", periph_id, {}, entry_id)

    _coordinator("1", "unknown")._drop_ignored_peripherals({"1": {}, "2": {}}, {})

    assert [(m["periph_id"], m["entry_id"]) for m in get_mapping_registry()] == [
        ("2", ENTRY_ID),
        ("1", "other"),
    ]


@pytest.mark.parametrize("refresh", ["_async_full_refresh", "_async_partial_refresh"])
def test_refresh(refresh, caplog):
    """A refresh neither adds an ignored peripheral nor says it is unknown."""
    coordinator = _coordinator("2")
    coordinator.data = {"1": {"periph_id": "1", "ha_entity": "light"}}
    coordinator._dynamic_peripherals = dict(coordinator.data)
    body = [{"periph_id": i, "name": f"Name {i}"} for i in ("1", "2", "3")]
    coordinator.client.get_periph_caract.return_value = {"success": 1, "body": body}
    coordinator._async_full_data_retreive = AsyncMock(return_value=([], [], body))

    with caplog.at_level(logging.WARNING):
        asyncio.run(getattr(coordinator, refresh)())

    assert "2" not in coordinator.data
    assert coordinator.data["1"]["name"] == "Name 1"
    # The only warning is about the new peripheral, added by a full refresh
    warnings = [record.getMessage() for record in caplog.records]
    if refresh == "_async_full_refresh":
        assert len(warnings) == 1 and "3" in warnings[0]
    else:
        assert warnings == []


def test_full_refresh_keeps_the_names_of_the_form():
    coordinator = _coordinator("2")
    coordinator.data = {}
    coordinator.ignored_data = {"2": {"name": "Old", "room_name": "Attic"}}
    coordinator._async_full_data_retreive = AsyncMock(
        return_value=([], [], [{"periph_id": "2", "name": "New"}])
    )

    asyncio.run(coordinator._async_full_refresh())

    assert coordinator.ignored_data["2"] == {
        "periph_id": "2",
        "name": "New",
        "room_name": "Attic",
    }
    assert coordinator.data == {}
    assert set(coordinator.get_box_peripherals()) == {"2"}


@pytest.mark.parametrize(
    ("included", "expected"),
    [
        ((), set()),
        ((LAMP,), {LAMP, METER, *CHANNELS}),
        (("98",), {"98"}),
        # Grandchildren too, and an id the box does not have
        (("1", "42"), {"1", "2", "3", "42"}),
    ],
)
def test_included_with_children(included, expected):
    children = {LAMP: [METER, *CHANNELS], 1: ["2"], "2": ["3"]}
    assert included_with_children(children, included) == expected


def test_selection():
    """Outside of it, a peripheral is ignored, even one added later."""
    coordinator = _coordinator("98")
    coordinator.included_peripherals = frozenset({LAMP, "42"})
    data, children = _strip()
    data["7"] = {}

    coordinator._apply_selection(data, children)

    assert coordinator.ignored_peripherals == {"7", "98"}
    assert [coordinator.is_ignored(i) for i in (LAMP, "98", "99", "42", "7")] == [
        False,
        True,
        False,
        False,
        True,
    ]
    # Added later on the box
    assert coordinator.is_ignored("8")
    assert not coordinator.is_ignored("8", LAMP)
    assert coordinator.is_ignored("8", "7")


def test_no_selection():
    """Every peripheral, except the ignored ones."""
    coordinator = _coordinator("98")
    data, children = _strip()

    coordinator._apply_selection(data, children)

    assert coordinator.ignored_peripherals == {"98"}
    assert coordinator.is_ignored("98")
    assert not coordinator.is_ignored("8")
