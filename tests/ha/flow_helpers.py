"""Helpers shared by the tests of the config and reconfigure flows."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType


def suggested_rooms(form: dict[str, Any]) -> dict[str, str]:
    """Return the areas the rooms step suggests, {field: area_id}."""
    return {
        str(key): key.description["suggested_value"]
        for key in form["data_schema"].schema
        if key.description and key.description.get("suggested_value")
    }


async def submit_rooms(
    hass: HomeAssistant, result: dict[str, Any], rooms: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Submit the rooms step if shown; by default, as the frontend fills it."""
    if result["type"] is not FlowResultType.FORM or result["step_id"] != "rooms":
        return result
    user_input = suggested_rooms(result) if rooms is None else rooms
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], user_input
    )
    await hass.async_block_till_done()
    return result
