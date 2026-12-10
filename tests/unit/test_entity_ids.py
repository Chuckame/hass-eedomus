"""Unit tests for the entity IDs based on the API code (entity_ids.py).

The behavior inside Home Assistant is covered by tests/ha/test_entity_ids.py.

Run: python3 -m pytest tests/unit/test_entity_ids.py
"""

import pytest

from custom_components.eedomus.entity_ids import suggest_object_id

pytestmark = pytest.mark.unit

ENTRY = "01ENTRY"


@pytest.mark.parametrize(
    ("domain", "key", "expected"),
    [
        ("light", "123", "eedomus_123"),
        ("sensor", "123", "eedomus_123"),
        ("select", "123_select", "eedomus_123"),
        ("climate", "123_climate", "eedomus_123"),
        ("sensor", "123_battery", "eedomus_123_battery"),
        ("sensor", "eedomus_123_history", "eedomus_123_history"),
        ("sensor", "eedomus_history_progress_123", "eedomus_123_history_progress"),
    ],
)
def test_entities_of_a_peripheral(domain, key, expected):
    assert suggest_object_id(domain, f"{ENTRY}_{key}", ENTRY) == expected


@pytest.mark.parametrize(
    ("domain", "unique_id"),
    [
        # Box-wide entities
        ("sensor", f"{ENTRY}_eedomus_history_progress_global"),
        ("sensor", f"{ENTRY}_eedomus_history_stats"),
        # Legacy formats, other config entry
        ("light", "123"),
        ("scene", "123_scene"),
        ("light", "01OTHER_123"),
        # Suffixes unknown, or of another domain
        ("sensor", f"{ENTRY}_123_select"),
        ("binary_sensor", f"{ENTRY}_123_battery"),
        ("sensor", f"{ENTRY}_123_battery_2"),
        ("light", f"{ENTRY}_abc123"),
        ("light", f"{ENTRY}_"),
        ("light", None),
        ("light", 123),
    ],
)
def test_other_entities_are_left_alone(domain, unique_id):
    assert suggest_object_id(domain, unique_id, ENTRY) is None
