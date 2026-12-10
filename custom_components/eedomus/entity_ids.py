"""Entity IDs based on the eedomus API code (periph_id).

The API code never changes, whereas the peripheral name can be edited on the
box at any time. `suggest_object_id` is the single place that decides
which entity_id an entity should have.
"""

from __future__ import annotations

import re

from homeassistant.core import callback

# (entity domain or None for any, unique_id without the "<entry_id>_" prefix,
# suffix of the object id). A unique_id that matches none of them belongs to a
# box-wide entity or to a legacy format, and is left alone.
_OBJECT_ID_RULES = (
    (None, re.compile(r"([0-9]+)"), ""),
    ("select", re.compile(r"([0-9]+)_select"), ""),
    ("climate", re.compile(r"([0-9]+)_climate"), ""),
    ("sensor", re.compile(r"([0-9]+)_battery"), "_battery"),
    ("sensor", re.compile(r"eedomus_([0-9]+)_history"), "_history"),
    (
        "sensor",
        re.compile(r"eedomus_history_progress_([0-9]+)"),
        "_history_progress",
    ),
)


def suggest_object_id(domain: str, unique_id: str, entry_id: str) -> str | None:
    """Return the object id of a peripheral's entity, None to leave it alone."""
    prefix = f"{entry_id}_"
    if not isinstance(unique_id, str) or not unique_id.startswith(prefix):
        return None
    key = unique_id.removeprefix(prefix)
    for rule_domain, pattern, suffix in _OBJECT_ID_RULES:
        if rule_domain in (None, domain) and (match := pattern.fullmatch(key)):
            return f"eedomus_{match[1]}{suffix}"
    return None


class PeriphEntityIdMixin:
    """Suggest an entity_id based on the API code of the peripheral.

    An integration suggests an entity_id, without the device name being
    prefixed to it, by setting `entity_id` before the entity is registered.
    Starting to be added to a platform is the first moment the entity knows
    its domain. Home Assistant ignores the suggestion for entities that are
    already in the entity registry.
    """

    @callback
    def add_to_platform_start(self, hass, platform, parallel_updates) -> None:
        """Suggest the entity_id once the platform is known."""
        super().add_to_platform_start(hass, platform, parallel_updates)
        if self.entity_id is not None or platform.config_entry is None:
            return
        object_id = suggest_object_id(
            platform.domain, self.unique_id, platform.config_entry.entry_id
        )
        if object_id is not None:
            self.entity_id = f"{platform.domain}.{object_id}"
