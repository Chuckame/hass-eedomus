"""Unit tests for the rules of the automatic cleanup (peripheral_cleanup.py).

The behavior inside Home Assistant is covered by
tests/ha/test_peripheral_cleanup.py.

Run: python3 -m pytest tests/unit/test_peripheral_cleanup.py
"""

from types import SimpleNamespace

import pytest

from custom_components.eedomus.entity_ids import device_periph_id, entity_periph_id
from custom_components.eedomus.peripheral_cleanup import (
    decide_cleanup,
    listed_periph_ids,
    present_periph_ids,
)

pytestmark = pytest.mark.unit

ENTRY = "01ENTRY"
TEN = [str(number) for number in range(1, 11)]
NOTHING = frozenset()


@pytest.mark.parametrize(
    ("missing", "removed"),
    [(0, 0), (1, 1), (3, 3), (4, 0), (9, 0), (10, 0)],
)
def test_removes_up_to_30_percent(missing, removed):
    """Exactly 30% is removed; above, nothing is and it is reported."""
    listed = frozenset(TEN[missing:]) | {"999"}
    decision = decide_cleanup(TEN, listed)

    gone = frozenset(TEN[:missing])
    assert decision.remove == (gone if removed else NOTHING)
    assert decision.refused == (NOTHING if removed == missing else gone)


@pytest.mark.parametrize("listed", [None, frozenset()])
def test_removes_nothing_without_a_list(listed):
    assert decide_cleanup(TEN, listed) == (NOTHING, NOTHING)


def test_nothing_known():
    assert decide_cleanup([], frozenset({"1"})) == (NOTHING, NOTHING)


def test_a_small_box_is_protected_too():
    """One peripheral out of three is more than 30%."""
    assert decide_cleanup({"1", "2", "3"}, frozenset({"1", "2"})) == (
        NOTHING,
        frozenset({"3"}),
    )


def test_listed_ids():
    response = {"success": 1, "body": [{"periph_id": "1"}, {"periph_id": 2}]}
    assert listed_periph_ids(response) == {"1", "2"}


@pytest.mark.parametrize(
    "response",
    [
        None,
        [],
        {},
        {"success": 0, "error": "Timeout"},
        {"success": 0, "body": [{"periph_id": "1"}]},
        {"success": 1},
        {"success": 1, "body": None},
        {"success": 1, "body": []},
        {"success": 1, "body": {"periph_id": "1"}},
        {"success": 1, "body": ["1"]},
        {"success": 1, "body": [{"periph_id": "1"}, {"name": "no id"}]},
        {"success": 1, "body": [{"periph_id": "1"}, {"periph_id": ""}]},
    ],
)
def test_unreliable_list(response):
    assert listed_periph_ids(response) is None


def _answer(*periph_ids):
    return {"success": 1, "body": [{"periph_id": id_} for id_ in periph_ids]}


FAILURE = {"success": 0, "error": "Timeout"}


@pytest.mark.parametrize(
    ("periph_list", "caract", "value_list", "present"),
    [
        (_answer("1"), _answer("2"), _answer("3"), {"1", "2", "3"}),
        (_answer("1"), _answer("1"), _answer(), {"1"}),
        (_answer("1"), _answer("1"), FAILURE, {"1"}),
        # Not certain, whatever the list of values says
        (FAILURE, _answer("1", "2"), _answer("1", "2"), None),
        (_answer("1", "2"), FAILURE, _answer("1", "2"), None),
        (_answer("1", "2"), _answer(), _answer("1", "2"), None),
    ],
)
def test_present_ids(periph_list, caract, value_list, present):
    assert present_periph_ids(periph_list, caract, value_list) == present


@pytest.mark.parametrize(
    ("platform", "domain", "key", "expected"),
    [
        ("eedomus", "light", "123", "123"),
        ("eedomus", "select", "123_select", "123"),
        ("eedomus", "sensor", "123_battery", "123"),
        ("eedomus", "sensor", "eedomus_123_history", "123"),
        ("eedomus", "sensor", "eedomus_history_progress_123", "123"),
        ("eedomus", "sensor", "eedomus_history_progress_global", None),
        ("eedomus", "sensor", "123_other", None),
        ("other", "light", "123", None),
    ],
)
def test_entity_periph_id(platform, domain, key, expected):
    entity = SimpleNamespace(
        platform=platform, domain=domain, unique_id=f"{ENTRY}_{key}"
    )
    assert entity_periph_id(entity, ENTRY) == expected


@pytest.mark.parametrize(
    ("identifiers", "expected"),
    [
        ({("eedomus", f"{ENTRY}_123")}, "123"),
        ({("eedomus", f"{ENTRY}_123"), ("other", "456")}, "123"),
        ({("eedomus", f"eedomus_box_{ENTRY}")}, None),
        ({("eedomus", f"eedomus_box_main_{ENTRY}")}, None),
        ({("eedomus", f"eedomus_box_{ENTRY}"), ("eedomus", f"{ENTRY}_123")}, None),
        ({("eedomus", "01OTHER_123")}, None),
        ({("eedomus", "123")}, None),
        ({("other", f"{ENTRY}_123")}, None),
        (set(), None),
    ],
)
def test_device_periph_id(identifiers, expected):
    device = SimpleNamespace(identifiers=identifiers)
    assert device_periph_id(device, ENTRY) == expected
