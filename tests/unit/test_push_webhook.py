"""The parameters and the values the box pushes to its webhook.

The webhook itself is tested in a real Home Assistant (tests/ha).
"""

import pytest

from custom_components.eedomus.push_webhook import parse_params
from custom_components.eedomus.value_resolver import value_text


@pytest.mark.parametrize(
    ("params", "expected"),
    [
        ({"periph_id": "123"}, ("123", None)),
        ({"periph_id": " 123 ", "value": " "}, ("123", None)),
        ({"periph_id": 123, "value": 0}, ("123", "0")),
        ({"periph_id": "123", "value": 21.5}, ("123", "21.5")),
        ({"periph_id": "123", "value": None, "other": []}, ("123", None)),
    ],
)
def test_parameters(params, expected):
    assert parse_params(params) == expected


@pytest.mark.parametrize(
    "params",
    [
        {},
        {"periph_id": "all"},
        {"periph_id": "1,2"},
        {"periph_id": "-1"},
        {"periph_id": 12.0},
        {"periph_id": False},
        {"periph_id": "123", "value": True},
        {"periph_id": "123", "value": ["1"]},
        {"periph_id": "123", "value": "x" * 256},
    ],
)
def test_invalid_parameters(params):
    with pytest.raises(ValueError):
        parse_params(params)


VALUES = [
    {"value": "0", "description": "Off"},
    {"value": 100, "description": "On"},
    {"value": "50"},
]


@pytest.mark.parametrize(
    ("periph", "value", "text"),
    [
        ({"value_type": "list", "values": VALUES}, "0", "Off"),
        ({"value_type": "list", "values": VALUES}, "100", "On"),
        ({"value_type": "list", "values": VALUES}, "50", ""),
        ({"value_type": "list", "values": VALUES}, "51", None),
        ({"value_type": "list"}, "0", None),
        ({"value_type": "float"}, "-3.5", ""),
        ({"value_type": "float"}, "3,5", None),
        ({"value_type": "float"}, "inf", None),
        (
            {"value_type": "float", "values": [{"value": "x", "description": "X"}]},
            "x",
            "X",
        ),
        ({"value_type": "string"}, "Hello", ""),
        ({}, "Hello", ""),
    ],
)
def test_value_text(periph, value, text):
    assert value_text(periph, value) == text
