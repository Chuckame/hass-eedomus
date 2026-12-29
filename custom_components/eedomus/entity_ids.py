"""Entity IDs based on the eedomus API code (periph_id).

The API code never changes, whereas the peripheral name can be edited on the
box at any time. `suggest_object_id` is the single place that decides
which entity_id an entity should have; it is used when an entity is created
(PeriphEntityIdMixin) and by the rename action of the options form
(async_rename_entity_ids).
"""

from __future__ import annotations

import asyncio
import re
from functools import partial

from homeassistant.core import callback

from .const import DOMAIN
from .log import box_log_context, get_logger, resolve_box_tag

_LOGGER = get_logger(__name__)

# (entity domain or None for any, unique_id without the "<entry_id>_" prefix,
# suffix of the object id). A unique_id that matches none of them belongs to a
# box-wide entity or to a legacy format, and is left alone.
_OBJECT_ID_RULES = (
    (None, re.compile(r"([0-9]+)"), ""),
    ("select", re.compile(r"([0-9]+)_select"), ""),
    ("climate", re.compile(r"([0-9]+)_climate"), ""),
    ("sensor", re.compile(r"([0-9]+)_battery"), "_battery"),
    ("sensor", re.compile(r"([0-9]+)_last_contact"), "_last_contact"),
    ("sensor", re.compile(r"eedomus_([0-9]+)_history"), "_history"),
    (
        "sensor",
        re.compile(r"eedomus_history_progress_([0-9]+)"),
        "_history_progress",
    ),
)

# How long to wait for renamed entities to come back in the state machine
_RENAME_TIMEOUT = 10


def _parse_unique_id(
    domain: str, unique_id: str, entry_id: str
) -> tuple[str, str] | None:
    """Return the periph_id and the object id suffix of a peripheral's entity."""
    prefix = f"{entry_id}_"
    if not isinstance(unique_id, str) or not unique_id.startswith(prefix):
        return None
    key = unique_id.removeprefix(prefix)
    for rule_domain, pattern, suffix in _OBJECT_ID_RULES:
        if rule_domain in (None, domain) and (match := pattern.fullmatch(key)):
            return match[1], suffix
    return None


def suggest_object_id(domain: str, unique_id: str, entry_id: str) -> str | None:
    """Return the object id of a peripheral's entity, None to leave it alone."""
    parsed = _parse_unique_id(domain, unique_id, entry_id)
    return f"eedomus_{parsed[0]}{parsed[1]}" if parsed else None


def entity_periph_id(entity, entry_id: str) -> str | None:
    """Return the periph_id of an entity registry entry, None if it has none."""
    if entity.platform != DOMAIN:
        return None
    parsed = _parse_unique_id(entity.domain, entity.unique_id, entry_id)
    return parsed[0] if parsed else None


def device_periph_id(device, entry_id: str) -> str | None:
    """Return the periph_id of a device registry entry, None if it has none.

    The devices of the box itself (eedomus_box_...) have none.
    """
    keys = [
        identifier[1] for identifier in device.identifiers if identifier[0] == DOMAIN
    ]
    if len(keys) != 1:
        return None
    match = re.fullmatch(rf"{re.escape(entry_id)}_([0-9]+)", keys[0])
    return match[1] if match else None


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


async def async_rename_entity_ids(hass, config_entry) -> int:
    """Rename the registered entities of a config entry after their API code.

    Home Assistant must be running: the recorder then moves the states and
    statistics of each entity to its new entity_id. Returns the number of
    renamed entities.
    """
    from homeassistant.helpers import entity_registry as er

    with box_log_context(resolve_box_tag(config_entry)):
        registry = er.async_get(hass)
        targets = {}
        for entity in er.async_entries_for_config_entry(
            registry, config_entry.entry_id
        ):
            if entity.platform != DOMAIN:
                continue
            object_id = suggest_object_id(
                entity.domain, entity.unique_id, config_entry.entry_id
            )
            if object_id is None:
                continue
            target = f"{entity.domain}.{object_id}"
            if target != entity.entity_id:
                targets[entity.entity_id] = target

        with_statistics = await _async_with_statistics(hass, set(targets.values()))
        renamed = 0
        live = []
        for old, new in targets.items():
            if registry.async_get(new) or not hass.states.async_available(new):
                _LOGGER.warning(
                    "Not renaming %s: %s is already used by another entity", old, new
                )
                continue
            if new in with_statistics:
                _LOGGER.warning(
                    "Not renaming %s: statistics already exist for %s, left by "
                    "a former entity, and those of %s would be detached from it. "
                    "Delete them in Developer tools > Statistics to rename it",
                    old,
                    new,
                    old,
                )
                continue
            has_state = hass.states.get(old) is not None
            try:
                registry.async_update_entity(old, new_entity_id=new)
            except Exception:
                _LOGGER.exception("Failed to rename %s to %s", old, new)
                continue
            _LOGGER.info("Renamed %s to %s", old, new)
            renamed += 1
            if has_state:
                live.append(new)

        await _async_wait_for_states(hass, live)
        _LOGGER.info(
            "Renamed %d of the %d entities whose ID was not based on the API code",
            renamed,
            len(targets),
        )
        return renamed


async def _async_with_statistics(hass, entity_ids: set[str]) -> set[str]:
    """Return the entity_ids the recorder already holds statistics for.

    The recorder refuses to move statistics onto an existing statistic_id:
    old releases imported the history to a fictitious sensor.eedomus_<API code>.
    """
    if not entity_ids or "recorder" not in hass.config.components:
        return set()
    from homeassistant.components.recorder import get_instance
    from homeassistant.components.recorder.statistics import get_metadata

    return set(
        await get_instance(hass).async_add_executor_job(
            partial(get_metadata, hass, statistic_ids=entity_ids)
        )
    )


async def _async_wait_for_states(hass, entity_ids: list[str]) -> None:
    """Wait until renamed entities are back in the state machine.

    Home Assistant re-adds a renamed entity in a background task. Reloading
    the config entry, as saving the options does, before it is over would
    make the entity unavailable.
    """
    from homeassistant.helpers.event import async_track_state_change_event

    pending = {entity_id for entity_id in entity_ids if not hass.states.get(entity_id)}
    if not pending:
        return
    done = asyncio.Event()

    @callback
    def _state_changed(event) -> None:
        pending.discard(event.data["entity_id"])
        if not pending:
            done.set()

    unsubscribe = async_track_state_change_event(hass, list(pending), _state_changed)
    try:
        async with asyncio.timeout(_RENAME_TIMEOUT):
            await done.wait()
    except TimeoutError:
        _LOGGER.warning("Renamed entities still not available: %s", sorted(pending))
    finally:
        unsubscribe()


@callback
def async_move_entity(
    hass, entry, unique_id: str, former_domain: str, domain: str
) -> str | None:
    """Move the entity of a peripheral to another domain, as it was customized.

    The entity keeps its object id and what the user changed; the entity of
    the former domain is removed, with its history. To be called before the
    platforms are set up. Returns the new entity_id, None when there was
    nothing to move.
    """
    from homeassistant.helpers import entity_registry as er

    registry = er.async_get(hass)
    former_id = registry.async_get_entity_id(former_domain, DOMAIN, unique_id)
    if former_id is None:
        return None
    try:
        entity_id = registry.async_get_entity_id(domain, DOMAIN, unique_id)
        if entity_id is None:
            entity_id = _async_copy_entity(
                hass, registry, entry, registry.async_get(former_id), domain
            )
        registry.async_remove(former_id)
    except Exception:
        _LOGGER.exception("Failed to replace %s by a %s", former_id, domain)
        return None
    _LOGGER.info("%s is now %s", former_id, entity_id)
    return entity_id


@callback
def _async_copy_entity(hass, registry, entry, former, domain: str) -> str:
    """Register an entity in another domain, as the user customized it."""
    from homeassistant.helpers.entity_registry import RegistryEntryHider

    object_id = former.entity_id.split(".", 1)[1]
    new = registry.async_get_or_create(
        domain,
        DOMAIN,
        former.unique_id,
        config_entry=entry,
        device_id=former.device_id,
        suggested_object_id=object_id,
    )
    # Home Assistant revives an entity it once removed, with its ID and
    # customizations of the time: those of today win.
    target = f"{domain}.{object_id}"
    new_id = {}
    if (
        new.entity_id != target
        and registry.async_get(target) is None
        and hass.states.async_available(target)
    ):
        new_id["new_entity_id"] = target
    by_user = former.hidden_by is RegistryEntryHider.USER
    new = registry.async_update_entity(
        new.entity_id,
        name=former.name,
        icon=former.icon,
        area_id=former.area_id,
        labels=former.labels,
        aliases=former.aliases,
        disabled_by=former.disabled_by,
        hidden_by=former.hidden_by if by_user else None,
        **new_id,
    )
    # The voice assistants, among others; not what only suits one domain
    domains = {former.domain, domain}
    for key in set(former.options) | set(new.options):
        if key.split(".", 1)[0] in domains:
            continue
        registry.async_update_entity_options(
            new.entity_id, key, former.options.get(key)
        )
    return new.entity_id
