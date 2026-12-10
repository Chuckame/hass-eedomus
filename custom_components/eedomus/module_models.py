"""Manufacturer and model of the Z-Wave and Zigbee modules.

The API gives a Zigbee module in plain text, but a Z-Wave one as identifiers:
zwave_models.json names them. That table is derived from the Z-Wave JS device
database (see zwave_models.LICENSE) by scripts/zwave/generate_zwave_models.py.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .log import get_logger

_LOGGER = get_logger(__name__)

_ZWAVE_MODELS_FILE = Path(__file__).with_name("zwave_models.json")

# The content of the file, None until it is loaded
_zwave_models: dict[str, Any] | None = None


async def async_load_zwave_models(hass) -> None:
    """Load the Z-Wave table, once per Home Assistant run."""
    global _zwave_models
    if _zwave_models is None:
        _zwave_models = await hass.async_add_executor_job(
            _read_zwave_models, _ZWAVE_MODELS_FILE
        )


def _read_zwave_models(path: Path) -> dict[str, Any]:
    """Read the Z-Wave table; an unusable file gives an empty one."""
    try:
        models = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(models, dict):
            raise ValueError("not a JSON object")
    except (OSError, ValueError) as err:
        _LOGGER.warning("Z-Wave modules will not be named, no table: %s", err)
        return {}
    return models


def identify_module(periph: dict[str, Any]) -> tuple[str | None, str | None] | None:
    """Return the (manufacturer, model) of the module of a peripheral.

    Returns None when the peripheral has no module identifiers, and
    (None, None) when it has some but the module is unknown.
    """
    manufacturer = _text(periph.get("manufacturer_name"))
    model = _text(periph.get("model_identifier"))
    if manufacturer or model:
        return manufacturer, model

    ids = [
        _text(periph.get(key))
        for key in ("MANUFACTURER_ID", "PRODUCT_TYPE_ID", "PRODUCT_ID")
    ]
    if None in ids:
        return None
    return _zwave_model(*ids)


def _zwave_model(
    manufacturer_id: str, product_type_id: str, product_id: str
) -> tuple[str | None, str | None]:
    """Look a Z-Wave module up in the table."""
    if not _zwave_models:
        return None, None
    try:
        # A missing identifier raises a KeyError, a malformed file any of them
        position = _zwave_models["ids"][manufacturer_id][product_type_id][product_id]
        manufacturer, label, description = _zwave_models["models"][position]
        manufacturer = _zwave_models["manufacturers"][manufacturer]
    except (KeyError, IndexError, TypeError, ValueError):
        return None, None
    model = f"{label} ({description})" if label and description else label
    return manufacturer or None, model or description or None


def _text(value: Any) -> str | None:
    """Return a value of the API as text, None when it is blank."""
    return (str(value).strip() or None) if value is not None else None
