"""Selector of peripherals for the options form."""

from __future__ import annotations

import unicodedata
from collections.abc import Iterable

from homeassistant.helpers.selector import (
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)

from .const import COORDINATOR, DOMAIN


def entry_peripherals(
    hass, config_entry, domains: Iterable[str] | None = None
) -> dict[str, dict]:
    """Return the peripherals of a config entry mapped to some domains.

    Without domains: all those of the box, even the ignored ones. Empty when
    the entry has no coordinator: setup failed, push-only mode.
    """
    entry_data = hass.data.get(DOMAIN, {}).get(config_entry.entry_id, {})
    coordinator = entry_data.get(COORDINATOR)
    data = getattr(coordinator, "data", None) or {}
    if domains is None:
        data = {**getattr(coordinator, "ignored_data", {}), **data}
    return {
        periph_id: periph
        for periph_id, periph in data.items()
        if isinstance(periph, dict)
        and (domains is None or periph.get("ha_entity") in domains)
    }


def peripheral_options(
    peripherals: dict[str, dict], selected: Iterable[str] = ()
) -> list[dict[str, str]]:
    """Return the choices "name — room — API code", sorted by room then name.

    The selected ids are always offered, last when the box does not return
    them any more: Home Assistant refuses a value that is not in the list.
    """

    def _sort_key(periph_id: str) -> tuple[str, str, str]:
        periph = peripherals[periph_id]
        room, name = (
            # Decomposed, so that accented letters are not sorted after "z"
            unicodedata.normalize("NFKD", str(periph.get(field) or "")).casefold()
            for field in ("room_name", "name")
        )
        return room, name, periph_id

    def _label(periph_id: str) -> str:
        periph = peripherals[periph_id]
        parts = (periph.get("name"), periph.get("room_name"), periph_id)
        return " — ".join(str(part) for part in parts if part)

    known = sorted(peripherals, key=_sort_key)
    gone = sorted(set(selected) - set(peripherals))
    return [{"value": i, "label": _label(i)} for i in known] + [
        {"value": i, "label": i} for i in gone
    ]


def peripheral_selector(
    peripherals: dict[str, dict], selected: Iterable[str] = ()
) -> SelectSelector:
    """Return a dropdown to select several peripherals."""
    return SelectSelector(
        SelectSelectorConfig(
            options=peripheral_options(peripherals, selected),
            multiple=True,
            mode=SelectSelectorMode.DROPDOWN,
        )
    )
