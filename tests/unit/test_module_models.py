"""Manufacturer and model of the Z-Wave and Zigbee modules."""

import json
from unittest.mock import MagicMock

import pytest

from custom_components.eedomus import module_models

pytestmark = pytest.mark.unit

FGS_221 = {"MANUFACTURER_ID": "271", "PRODUCT_TYPE_ID": "512", "PRODUCT_ID": "4106"}


def make_hass():
    """Return a hass running the executor jobs at once, and their list."""
    jobs = []

    async def _executor_job(target, *args):
        jobs.append(target)
        return target(*args)

    hass = MagicMock()
    hass.async_add_executor_job = _executor_job
    return hass, jobs


@pytest.fixture(autouse=True)
def not_loaded(monkeypatch):
    """Forget the table between the tests."""
    monkeypatch.setattr(module_models, "_zwave_models", None)


@pytest.fixture
def table(monkeypatch):
    """Load the table of the integration."""
    monkeypatch.setattr(
        module_models,
        "_zwave_models",
        module_models._read_zwave_models(module_models._ZWAVE_MODELS_FILE),
    )


def test_zwave_module(table):
    assert module_models.identify_module(FGS_221) == (
        "Fibargroup",
        "FGS-221 (Double Relay Switch 2x1.5kW)",
    )


def test_zwave_module_without_description(monkeypatch):
    monkeypatch.setattr(
        module_models,
        "_zwave_models",
        {
            "manufacturers": ["Fake Corp"],
            "models": [[0, "FK1", ""], [0, "", ""]],
            "ids": {"271": {"512": {"4106": 0, "4107": 1}}},
        },
    )
    assert module_models.identify_module(FGS_221) == ("Fake Corp", "FK1")
    assert module_models.identify_module(FGS_221 | {"PRODUCT_ID": 4107}) == (
        "Fake Corp",
        None,
    )


@pytest.mark.parametrize(
    "ids",
    [
        {"MANUFACTURER_ID": "65535"},
        {"PRODUCT_TYPE_ID": "65535"},
        {"PRODUCT_ID": "65535"},
        {"PRODUCT_ID": "not a number"},
    ],
)
def test_unknown_zwave_module(table, ids):
    assert module_models.identify_module(FGS_221 | ids) == (None, None)


@pytest.mark.parametrize(
    "periph",
    [
        {},
        {"MANUFACTURER_ID": "", "PRODUCT_TYPE_ID": "", "PRODUCT_ID": ""},
        {"MANUFACTURER_ID": "271", "PRODUCT_TYPE_ID": "512"},
        {"manufacturer_name": " ", "model_identifier": None},
    ],
)
def test_no_identifiers(table, periph):
    assert module_models.identify_module(periph) is None


def test_zigbee_module(table):
    assert module_models.identify_module(
        {"manufacturer_name": "Fake Zigbee", "model_identifier": "FZ-1"}
    ) == ("Fake Zigbee", "FZ-1")
    assert module_models.identify_module({"model_identifier": "FZ-1"}) == (
        None,
        "FZ-1",
    )


def test_table_not_loaded():
    assert module_models.identify_module(FGS_221) == (None, None)


@pytest.mark.asyncio
async def test_load_once_off_the_event_loop():
    hass, jobs = make_hass()
    await module_models.async_load_zwave_models(hass)
    await module_models.async_load_zwave_models(hass)
    assert len(jobs) == 1
    assert module_models.identify_module(FGS_221) != (None, None)


@pytest.mark.asyncio
@pytest.mark.parametrize("content", [None, "not JSON", "[]", b"\xff"])
async def test_unusable_file(tmp_path, monkeypatch, caplog, content):
    """A missing or broken table is only logged, and not read again."""
    path = tmp_path / "zwave_models.json"
    if content is not None:
        path.write_bytes(content if isinstance(content, bytes) else content.encode())
    monkeypatch.setattr(module_models, "_ZWAVE_MODELS_FILE", path)

    hass, jobs = make_hass()
    await module_models.async_load_zwave_models(hass)
    await module_models.async_load_zwave_models(hass)

    assert len(jobs) == 1
    assert "Z-Wave modules will not be named" in caplog.text
    assert module_models.identify_module(FGS_221) == (None, None)


@pytest.mark.parametrize(
    "content",
    [
        {"ids": []},
        {"ids": {"271": {"512": {"4106": 5}}}, "models": [], "manufacturers": []},
        {"ids": {"271": {"512": {"4106": 0}}}, "models": ["x"], "manufacturers": []},
        {
            "ids": {"271": {"512": {"4106": 0}}},
            "models": [[0, "FK1", ""]],
            "manufacturers": None,
        },
    ],
)
def test_malformed_table(monkeypatch, content):
    monkeypatch.setattr(module_models, "_zwave_models", content)
    assert module_models.identify_module(FGS_221) == (None, None)


def test_embedded_table():
    """The table is consistent and carries its origin and licence."""
    path = module_models._ZWAVE_MODELS_FILE
    table = json.loads(path.read_text(encoding="utf-8"))
    for types in table["ids"].values():
        for products in types.values():
            for position in products.values():
                manufacturer, label, description = table["models"][position]
                assert table["manufacturers"][manufacturer]
                assert label
                assert isinstance(description, str)
    assert table["version"] and table["commit"]
    copyright_line = "Copyright (c) 2018-2024 AlCalzone"
    assert copyright_line in table["license"]
    licence = path.with_name("zwave_models.LICENSE").read_text(encoding="utf-8")
    assert copyright_line in licence
