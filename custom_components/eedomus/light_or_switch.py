"""Expose a peripheral as a light or as a switch.

The eedomus box has a single usage for lights, whether they can dim or are
plain on/off relays. The mapping makes all of them lights; this module then
applies the options of the user: relays exposed as switches, and peripherals
forced to one or the other.

- `choose_domain` decides for one peripheral;
- `apply_light_or_switch` applies it once, right after the mapping;
- `async_move_entities` brings the entity registry in line at setup.
"""

from __future__ import annotations

from homeassistant.core import callback

from .const import CONF_FORCE_LIGHT, CONF_FORCE_SWITCH, CONF_RELAYS_AS_SWITCH, DOMAIN
from .entity import _get_config_value
from .log import get_logger
from .mapping_registry import register_device_mapping

_LOGGER = get_logger(__name__)

LIGHT_OR_SWITCH = ("light", "switch")

# Set on the peripherals whose domain was chosen here: the platforms must not
# second-guess it.
CHOSEN_KEY = "light_or_switch_chosen"

# Z-Wave command classes
_BINARY_SWITCH = "37"
_MULTILEVEL_SWITCH = "38"

_NUMERIC_VALUE_TYPES = ("float", "decimal", "int", "integer", "number", "numeric")


def _is_level(value) -> bool:
    """Tell whether a value lies strictly between off (0) and on (100)."""
    try:
        return 0 < float(value) < 100
    except (TypeError, ValueError):
        return False


def can_dim(periph: dict) -> bool:
    """Tell whether a peripheral can dim; False when nothing says so."""
    # "114,134,37" or "94:2,37:1" (class:version)
    classes = {
        item.split(":")[0].strip()
        for item in str(periph.get("SUPPORTED_CLASSES") or "").split(",")
    }
    values = [v for v in periph.get("values") or [] if isinstance(v, dict)]
    if _MULTILEVEL_SWITCH in classes or any(_is_level(v.get("value")) for v in values):
        return True
    if values or _BINARY_SWITCH in classes:
        return False
    return periph.get("value_type") in _NUMERIC_VALUE_TYPES


def choose_domain(
    periph_id: str,
    periph: dict,
    parent: dict,
    *,
    relays_as_switch: bool = False,
    force_light=(),
    force_switch=(),
) -> str | None:
    """Return the domain a mapped peripheral must be exposed in.

    `periph` and `parent` ({} if none) carry the result of the mapping.
    """
    domain = periph.get("ha_entity")
    if domain not in LIGHT_OR_SWITCH:
        return domain
    if periph_id in force_light:
        return "light"
    if periph_id in force_switch:
        return "switch"
    if domain == "switch" or not relays_as_switch:
        return domain
    subtype = periph.get("ha_subtype") or ""
    if (
        "rgb" in subtype
        or subtype == "color_temp"
        # A channel of a RGBW light
        or "rgbw" in (parent.get("ha_subtype") or "")
        or can_dim(periph)
    ):
        return "light"
    return "switch"


def apply_light_or_switch(hass, entry, data: dict[str, dict], complete: bool) -> None:
    """Apply the options of the user to the freshly mapped peripherals.

    `complete` is False when the box left a request unanswered: there is then
    no telling a dimmer from a relay.
    """

    def _parent(periph: dict) -> dict:
        return data.get(periph.get("parent_periph_id")) or {}

    # A lighting channel of a light is a light, whatever its own mapping
    for periph in data.values():
        if periph.get("usage_id") == "1" and _parent(periph).get("ha_entity") == (
            "light"
        ):
            periph.update(
                ha_entity="light",
                ha_subtype="brightness",
                justification="Parent is a light",
            )

    if entry is None:
        return
    relays_as_switch = bool(_get_config_value(entry, CONF_RELAYS_AS_SWITCH, False))
    force_light = set(_get_config_value(entry, CONF_FORCE_LIGHT, ()))
    force_switch = set(_get_config_value(entry, CONF_FORCE_SWITCH, ()))
    forced = force_light | force_switch
    for periph_id in sorted(forced):
        domain = data.get(periph_id, {}).get("ha_entity")
        if domain not in LIGHT_OR_SWITCH:
            _LOGGER.warning(
                "Peripheral %s cannot be forced to a light or a switch: it is %s",
                periph_id,
                f"mapped to {domain}" if domain else "not returned by the box",
            )
    if not complete:
        _LOGGER.warning(
            "The box did not return everything: the lights and switches that "
            "are not forced stay what they were until the next reload"
        )
        relays_as_switch = False
        for periph_id, domain in _registered_domains(hass, entry, data).items():
            if periph_id not in forced:
                (force_light if domain == "light" else force_switch).add(periph_id)

    # Decide everything from the mapping before changing any of it
    domains = {
        periph_id: choose_domain(
            periph_id,
            periph,
            _parent(periph),
            relays_as_switch=relays_as_switch,
            force_light=force_light,
            force_switch=force_switch,
        )
        for periph_id, periph in data.items()
    }
    for periph_id, domain in domains.items():
        if domain not in LIGHT_OR_SWITCH:
            continue
        periph = data[periph_id]
        changed = domain != periph["ha_entity"]
        if changed:
            periph.update(
                ha_entity=domain,
                ha_subtype="dimmable" if domain == "light" and can_dim(periph) else "",
                justification=f"Exposed as a {domain} by the integration options",
            )
            register_device_mapping(
                periph, periph.get("name", ""), periph_id, periph, entry.entry_id
            )
        if changed or periph_id in forced:
            periph[CHOSEN_KEY] = True


def _registered_domains(hass, entry, data: dict[str, dict]) -> dict[str, str]:
    """Return the peripherals registered as either a light or a switch."""
    from homeassistant.helpers import entity_registry as er

    registry = er.async_get(hass)
    registered = {}
    for periph_id in data:
        domains = [
            domain
            for domain in LIGHT_OR_SWITCH
            if registry.async_get_entity_id(
                domain, DOMAIN, f"{entry.entry_id}_{periph_id}"
            )
        ]
        if len(domains) == 1:
            registered[periph_id] = domains[0]
    return registered


@callback
def async_move_entities(hass, entry, data: dict[str, dict]) -> None:
    """Move the registered entities of the peripherals that changed domain.

    To be called before the platforms are set up, so that they find the
    entity already registered in its new domain.
    """
    from homeassistant.helpers import entity_registry as er

    registry = er.async_get(hass)
    for periph_id, periph in data.items():
        domain = periph.get("ha_entity")
        if domain not in LIGHT_OR_SWITCH:
            continue
        former_domain = "switch" if domain == "light" else "light"
        unique_id = f"{entry.entry_id}_{periph_id}"
        former_id = registry.async_get_entity_id(former_domain, DOMAIN, unique_id)
        if former_id is None:
            continue
        try:
            entity_id = registry.async_get_entity_id(domain, DOMAIN, unique_id)
            if entity_id is None:
                entity_id = _async_copy_entity(
                    hass, registry, entry, registry.async_get(former_id), domain
                )
            registry.async_remove(former_id)
        except Exception:
            _LOGGER.exception("Failed to replace %s by a %s", former_id, domain)
            continue
        _LOGGER.info("%s is now %s", former_id, entity_id)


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
    for key in (set(former.options) | set(new.options)) - set(LIGHT_OR_SWITCH):
        registry.async_update_entity_options(
            new.entity_id, key, former.options.get(key)
        )
    return new.entity_id
