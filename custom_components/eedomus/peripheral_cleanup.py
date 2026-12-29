"""Removal of the peripherals deleted on the eedomus box, or ignored by the user.

One way only: the box is the source of truth, nothing is ever deleted on it.

`decide_cleanup` holds the rules of the automatic cleanup and knows nothing
about Home Assistant. `async_remove_peripherals` removes whatever it is told
to, without any safeguard: deciding is up to its caller.
"""

from __future__ import annotations

from collections.abc import Iterable
from time import monotonic
from typing import Any, NamedTuple

from .const import CONF_AUTO_CLEANUP, COORDINATOR, DEFAULT_AUTO_CLEANUP, DOMAIN
from .entity import _get_config_value
from .entity import device_periph_id as hosting_periph_id
from .entity_ids import device_periph_id, entity_periph_id
from .log import box_log_context, get_logger, resolve_box_tag

_LOGGER = get_logger(__name__)

# Above this share of missing peripherals, the box is more likely to be at
# fault (reset, restored, half started...) than the user to have cleaned up.
MAX_MISSING_PERCENT = 30

# Seconds a peripheral must be missing from every answer of the box: one that
# is starting up may well report only some of them.
MISSING_DELAY = 15 * 60


class CleanupDecision(NamedTuple):
    """What the automatic cleanup does with the missing peripherals."""

    remove: frozenset[str]
    refused: frozenset[str]


def listed_periph_ids(response: Any) -> frozenset[str] | None:
    """Return the ids of an API response, None if it is not reliable.

    A failed call, a malformed body or an empty list says nothing about which
    peripherals exist.
    """
    if not isinstance(response, dict) or response.get("success") != 1:
        return None
    body = response.get("body")
    if not isinstance(body, list) or not body:
        return None
    if not all(isinstance(item, dict) and item.get("periph_id") for item in body):
        return None
    return frozenset(str(item["periph_id"]) for item in body)


def present_periph_ids(
    periph_list: Any, caract: Any, value_list: Any
) -> frozenset[str] | None:
    """Return the ids of the peripherals on the box, None if it is not certain.

    Every peripheral of these answers becomes an entity, so being in any of
    them is enough. Without both periph.list and periph.caract, a peripheral
    could look deleted while it is only absent from the one that is left. The
    list of values only adds to them: a box may have nothing to put in it.
    """
    listed = listed_periph_ids(periph_list)
    described = listed_periph_ids(caract)
    if listed is None or described is None:
        return None
    return listed | described | (listed_periph_ids(value_list) or frozenset())


def decide_cleanup(
    known: Iterable[str], listed: frozenset[str] | None
) -> CleanupDecision:
    """Return which of the known peripherals to remove, given those listed."""
    if not listed:
        return CleanupDecision(frozenset(), frozenset())
    known = frozenset(known)
    missing = known - listed
    if len(missing) * 100 > len(known) * MAX_MISSING_PERCENT:
        return CleanupDecision(frozenset(), missing)
    return CleanupDecision(missing, frozenset())


def registered_periph_ids(hass, entry) -> set[str]:
    """Return the peripherals having an entity or a device of a config entry."""
    from homeassistant.helpers import device_registry as dr
    from homeassistant.helpers import entity_registry as er

    periph_ids = {
        entity_periph_id(entity, entry.entry_id)
        for entity in er.async_entries_for_config_entry(
            er.async_get(hass), entry.entry_id
        )
    } | {
        device_periph_id(device, entry.entry_id)
        for device in dr.async_entries_for_config_entry(
            dr.async_get(hass), entry.entry_id
        )
    }
    return periph_ids - {None}


def _get_coordinator(hass, entry):
    """Return the coordinator of a config entry, None in push-only mode."""
    return hass.data.get(DOMAIN, {}).get(entry.entry_id, {}).get(COORDINATOR)


async def async_auto_cleanup(hass, entry, coordinator) -> None:
    """Remove the peripherals missing from the answers of the box just fetched.

    Never raises: a cleanup that fails must break neither the setup nor the
    refresh it is part of.
    """
    if not _get_config_value(entry, CONF_AUTO_CLEANUP, DEFAULT_AUTO_CLEANUP):
        return
    with box_log_context(resolve_box_tag(entry)):
        try:
            await _async_auto_cleanup(hass, entry, coordinator)
        except Exception:
            _LOGGER.exception("Failed to remove the peripherals deleted on the box")


async def _async_auto_cleanup(hass, entry, coordinator) -> None:
    """Apply decide_cleanup to a config entry."""
    listed = coordinator.fetched_periph_ids
    if listed is None:
        return
    # An ignored peripheral may still have a device, with kept children on it
    known = registered_periph_ids(hass, entry) - coordinator.ignored_peripherals
    decision = decide_cleanup(known, listed)
    if decision.refused and decision.refused != coordinator.refused_cleanup:
        _LOGGER.warning(
            "%d of the %d known peripherals are missing from the box (%s): this "
            "looks like a problem with the box, so none is removed. If they "
            "really were deleted, reload the integration, then delete their "
            "devices or entities from Home Assistant",
            len(decision.refused),
            len(known),
            ", ".join(sorted(decision.refused)),
        )
    coordinator.refused_cleanup = decision.refused
    now = monotonic()
    coordinator.missing_since = {
        periph_id: coordinator.missing_since.get(periph_id, now)
        for periph_id in decision.remove
    }
    remove = [
        periph_id
        for periph_id, since in coordinator.missing_since.items()
        if now - since >= MISSING_DELAY
    ]
    if remove:
        await async_remove_peripherals(hass, entry, remove)


async def async_remove_ignored(hass, entry, coordinator) -> None:
    """Remove the peripherals ignored by the user, at setup; never raises."""
    with box_log_context(resolve_box_tag(entry)):
        try:
            await async_remove_peripherals(hass, entry, coordinator.ignored_peripherals)
            _remove_empty_child_devices(hass, entry, coordinator.data)
        except Exception:
            _LOGGER.exception("Failed to remove the ignored peripherals")


def _remove_empty_child_devices(hass, entry, data: dict) -> None:
    """Remove the devices children had while their parent was ignored."""
    from homeassistant.helpers import device_registry as dr
    from homeassistant.helpers import entity_registry as er

    entity_registry = er.async_get(hass)
    for periph_id in data:
        if hosting_periph_id(data, periph_id) == periph_id:
            continue
        # One per device: the child had its own along with its device
        if entity_id := entity_registry.async_get_entity_id(
            "sensor", DOMAIN, f"{entry.entry_id}_{periph_id}_last_contact"
        ):
            entity_registry.async_remove(entity_id)

    device_registry = dr.async_get(hass)
    for device in list(
        dr.async_entries_for_config_entry(device_registry, entry.entry_id)
    ):
        periph_id = device_periph_id(device, entry.entry_id)
        if (
            periph_id in data
            and hosting_periph_id(data, periph_id) != periph_id
            and not er.async_entries_for_device(
                entity_registry, device.id, include_disabled_entities=True
            )
        ):
            device_registry.async_remove_device(device.id)


async def async_remove_peripherals(
    hass, entry, periph_ids: Iterable[str]
) -> frozenset[str]:
    """Remove peripherals of a config entry from Home Assistant.

    Removes their entities, then their devices left without any entity of this
    entry (children live on the device of their parent), then their data and
    history import state in the coordinator. What the recorder stored is left
    to Home Assistant.

    Nothing is checked: the peripherals may well still exist on the box.
    Returns the ids of those that had something in the registries.
    """
    from homeassistant.helpers import device_registry as dr
    from homeassistant.helpers import entity_registry as er

    periph_ids = frozenset(periph_ids)
    entity_registry = er.async_get(hass)
    device_registry = dr.async_get(hass)
    coordinator = _get_coordinator(hass, entry)
    data = coordinator.get_box_peripherals() if coordinator else {}
    removed: dict[str, str | None] = {}

    for entity in list(
        er.async_entries_for_config_entry(entity_registry, entry.entry_id)
    ):
        periph_id = entity_periph_id(entity, entry.entry_id)
        if periph_id not in periph_ids:
            continue
        device = device_registry.async_get(entity.device_id or "")
        entity_registry.async_remove(entity.entity_id)
        # An entity is named within its device
        names = (device.name if device else None, entity.original_name)
        removed.setdefault(
            periph_id,
            data.get(periph_id, {}).get("name") or " ".join(filter(None, names)),
        )

    for device in list(
        dr.async_entries_for_config_entry(device_registry, entry.entry_id)
    ):
        periph_id = device_periph_id(device, entry.entry_id)
        if periph_id not in periph_ids or any(
            entity.config_entry_id == entry.entry_id
            for entity in er.async_entries_for_device(
                entity_registry, device.id, include_disabled_entities=True
            )
        ):
            continue
        device_registry.async_remove_device(device.id)
        removed.setdefault(periph_id, device.name)

    # Last, because the entities read it
    if coordinator:
        await coordinator.async_forget_peripherals(periph_ids)

    for periph_id, name in sorted(removed.items()):
        _LOGGER.info("Removed peripheral %s (%s)", periph_id, name)
    if removed:
        _LOGGER.info("Removed %d peripherals from Home Assistant", len(removed))
    return frozenset(removed)


async def async_remove_device(hass, entry, device) -> bool:
    """Remove a device at the request of the user; return False to refuse.

    Accepted only when the box reports neither the peripheral of the device
    nor any of those whose entities are on it.
    """
    from homeassistant.helpers import entity_registry as er

    coordinator = _get_coordinator(hass, entry)
    if coordinator is None or coordinator.box_periph_ids is None:
        return False
    periph_ids = {device_periph_id(device, entry.entry_id)} | {
        entity_periph_id(entity, entry.entry_id)
        for entity in er.async_entries_for_device(
            er.async_get(hass), device.id, include_disabled_entities=True
        )
        if entity.config_entry_id == entry.entry_id
    }
    # None: a device of the box itself, or an entity of unknown origin
    if None in periph_ids or periph_ids & coordinator.box_periph_ids:
        return False
    with box_log_context(resolve_box_tag(entry)):
        await async_remove_peripherals(hass, entry, periph_ids)
    return True
