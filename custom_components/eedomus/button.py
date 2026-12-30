"""Button entity for eedomus integration.

For the actuators that only take an impulse, such as the "Opening (brief
contact)" usage of a gate: the box releases the contact by itself, so there is
no state to show and nothing to turn off.
"""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError

from .const import COORDINATOR, DOMAIN
from .entity import EedomusEntity
from .entity_ids import async_move_entity
from .log import get_logger

_LOGGER = get_logger(__name__)

# The value that closes the contact
PRESS_VALUE = "100"


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities
) -> None:
    """Set up eedomus button entities."""
    coordinator = hass.data[DOMAIN][entry.entry_id][COORDINATOR]
    async_add_entities(
        EedomusButton(coordinator, periph_id)
        for periph_id in coordinator.get_all_peripherals()
        if coordinator.data[periph_id].get("ha_entity") == "button"
    )


class EedomusButton(EedomusEntity, ButtonEntity):
    """Representation of an eedomus actuator that takes an impulse."""

    async def async_press(self) -> None:
        """Send the impulse, once.

        Straight to the box, without the retry of the other commands: it
        falls back to the nearest value, which makes no sense for an impulse,
        and hides the failures.
        """
        _LOGGER.debug("Pressing button %s", self._periph_id)
        result = await self.coordinator.client.set_periph_value(
            self._periph_id, PRESS_VALUE
        )
        if not isinstance(result, dict) or result.get("success") != 1:
            error = result.get("error") if isinstance(result, dict) else None
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="set_value_failed",
                translation_placeholders={"error": str(error or "Unknown error")},
            )


@callback
def async_move_entities(hass, entry, data: dict[str, dict]) -> None:
    """Move the entities of the peripherals that went from sensor to button.

    Or back. To be called before the platforms are set up, so that they find
    the entity already registered in its new domain.
    """
    for periph_id, periph in data.items():
        domain = periph.get("ha_entity")
        if domain not in ("sensor", "button"):
            continue
        former_domain = "sensor" if domain == "button" else "button"
        async_move_entity(
            hass, entry, f"{entry.entry_id}_{periph_id}", former_domain, domain
        )
