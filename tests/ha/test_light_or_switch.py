"""Lights exposed as switches, and the reverse, in a real Home Assistant."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.components.light import ATTR_SUPPORTED_COLOR_MODES, ColorMode
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import label_registry as lr
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.eedomus.const import DOMAIN
from custom_components.eedomus.mapping_registry import get_mapping_registry

from .fake_box import (
    BATTERY_ID,
    DIMMER_ID,
    MULTI_CHILD_1_ID,
    MULTI_CHILD_2_ID,
    MULTI_PARENT_ID,
    RELAY_ID,
    FakeEedomusBox,
)

ON_OFF = {
    "value_type": "list",
    "values": [
        {"value": "0", "description": "Off", "icon": ""},
        {"value": "100", "description": "On", "icon": ""},
    ],
}
DEFAULT_DOMAINS = {
    RELAY_ID: {"light"},
    DIMMER_ID: {"light"},
    MULTI_PARENT_ID: {"switch"},
    MULTI_CHILD_1_ID: {"switch"},
    MULTI_CHILD_2_ID: {"switch"},
}


def _registered(hass: HomeAssistant, entry: MockConfigEntry) -> dict[str, set[str]]:
    """Return the domains in which each light or switch is registered."""
    domains: dict[str, set[str]] = {}
    for entity in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id):
        if entity.domain in ("light", "switch"):
            key = entity.unique_id.removeprefix(f"{entry.entry_id}_")
            domains.setdefault(key, set()).add(entity.domain)
    return domains


def _domains(hass: HomeAssistant, entry: MockConfigEntry) -> dict[str, set[str]]:
    """Return the same, all of them being alive."""
    for entity in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id):
        if entity.domain in ("light", "switch"):
            assert hass.states.get(entity.entity_id).state in ("on", "off")
    return _registered(hass, entry)


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Set a config entry up and wait for its entities."""
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def _reload(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Reload a config entry."""
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED


async def _save(
    hass: HomeAssistant, entry: MockConfigEntry, **user_input: Any
) -> dict[str, Any]:
    """Submit the options form, which reloads the entry if it is accepted."""
    form = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        form["flow_id"], user_input
    )
    await hass.async_block_till_done()
    return result


async def _choices(
    hass: HomeAssistant, entry: MockConfigEntry, field: str
) -> list[str]:
    """Return the values offered by a selector of the options form."""
    form = await hass.config_entries.options.async_init(entry.entry_id)
    hass.config_entries.options.async_abort(form["flow_id"])
    selector = form["data_schema"].schema[field]
    return [option["value"] for option in selector.config["options"]]


async def test_default(hass: HomeAssistant, init_integration: MockConfigEntry) -> None:
    """Nothing changes until the user asks for it."""
    assert _domains(hass, init_integration) == DEFAULT_DOMAINS


async def test_relays_as_switch_and_back(
    hass: HomeAssistant, init_integration: MockConfigEntry
) -> None:
    """The option turns the relay, not the dimmer, into a switch."""
    await _save(hass, init_integration, relays_as_switch=True)
    assert init_integration.state is ConfigEntryState.LOADED
    assert _domains(hass, init_integration) == DEFAULT_DOMAINS | {RELAY_ID: {"switch"}}
    assert hass.states.get("switch.eedomus_1000001").name == "Hallway ceiling"
    assert hass.states.get("light.eedomus_1000001") is None
    # The panel reads the final mapping: the last registration wins
    mappings = {m["periph_id"]: m["ha_entity"] for m in get_mapping_registry()}
    assert mappings[RELAY_ID] == "switch"

    await _save(hass, init_integration, relays_as_switch=False)
    assert _domains(hass, init_integration) == DEFAULT_DOMAINS
    assert hass.states.get("light.eedomus_1000001").state == "off"
    assert hass.states.get("switch.eedomus_1000001") is None


async def test_overrides(
    hass: HomeAssistant, init_integration: MockConfigEntry
) -> None:
    """Each peripheral can be forced either way, whatever the option says."""
    await _save(
        hass,
        init_integration,
        relays_as_switch=True,
        force_light=[RELAY_ID, MULTI_CHILD_1_ID],
        force_switch=[DIMMER_ID],
    )
    assert _domains(hass, init_integration) == DEFAULT_DOMAINS | {
        DIMMER_ID: {"switch"},
        MULTI_CHILD_1_ID: {"light"},
    }
    light = hass.states.get("light.eedomus_1000005")
    assert light.state == "on"
    assert light.attributes[ATTR_SUPPORTED_COLOR_MODES] == [ColorMode.ONOFF]
    # A dimmer at 50% is on
    assert hass.states.get("switch.eedomus_1000002").state == "on"

    # A cleared selector is not submitted
    await _save(hass, init_integration)
    assert init_integration.options["force_light"] == []
    assert init_integration.options["force_switch"] == []
    assert _domains(hass, init_integration) == DEFAULT_DOMAINS | {RELAY_ID: {"switch"}}


@pytest.mark.parametrize("entry_options", [{"relays_as_switch": True}])
async def test_control_the_switch(
    hass: HomeAssistant, box: FakeEedomusBox, init_integration: MockConfigEntry
) -> None:
    """The switch sends 100 and 0 to the box."""
    for service, value, state in (("turn_on", "100", "on"), ("turn_off", "0", "off")):
        await hass.services.async_call(
            "switch", service, {"entity_id": "switch.eedomus_1000001"}, blocking=True
        )
        await hass.async_block_till_done()
        call = box.called("periph.value")[-1]
        assert (call["periph_id"], call["value"]) == (RELAY_ID, value)
        assert hass.states.get("switch.eedomus_1000001").state == state


async def test_other_switches_read_as_before(
    hass: HomeAssistant,
    box: FakeEedomusBox,
    init_integration: MockConfigEntry,
    full_refresh,
) -> None:
    """Only the switches chosen by the options are on at 50."""
    box.update(MULTI_CHILD_1_ID, last_value="50")
    await full_refresh()
    assert hass.states.get("switch.eedomus_1000005").state == "off"


@pytest.mark.parametrize("entry_options", [{"relays_as_switch": True}])
async def test_double_relay_of_lights(
    hass: HomeAssistant, box: FakeEedomusBox, config_entry: MockConfigEntry
) -> None:
    """Both channels of a lighting relay are switches, with their meter."""
    box.clear()
    box.add("1", "Lamps", "1", **ON_OFF, SUPPORTED_CLASSES="37,96", last_value="100")
    box.add("2", "Lamps 2", "1", **ON_OFF, parent_periph_id="1", last_value="0")
    box.add("3", "Lamps conso", "26", parent_periph_id="1", last_value="12")
    await _setup(hass, config_entry)

    assert _domains(hass, config_entry) == {"1": {"switch"}, "2": {"switch"}}
    assert hass.states.get("switch.eedomus_1").state == "on"
    assert hass.states.get("switch.eedomus_2").state == "off"
    meter = hass.states.get("sensor.eedomus_3")
    assert float(meter.state) == 12
    assert meter.attributes["device_class"] == "energy"


@pytest.mark.parametrize("entry_options", [{"force_switch": ["2"]}])
async def test_forced_channel_of_a_light(
    hass: HomeAssistant, box: FakeEedomusBox, config_entry: MockConfigEntry
) -> None:
    """The light platform does not take a forced channel back."""
    box.clear()
    box.add("1", "Lamps", "1", **ON_OFF, last_value="100")
    box.add("2", "Lamps 2", "1", **ON_OFF, parent_periph_id="1", last_value="100")
    await _setup(hass, config_entry)

    assert _domains(hass, config_entry) == {"1": {"light"}, "2": {"switch"}}


@pytest.mark.parametrize("entry_options", [{"relays_as_switch": True}])
async def test_rgbw_light(
    hass: HomeAssistant, box: FakeEedomusBox, config_entry: MockConfigEntry
) -> None:
    """A RGBW light and its channels stay lights."""
    box.clear()
    box.add("1", "Strip", "1", **ON_OFF, last_value="100")
    for key in "2345":
        box.add(key, f"Ch {key}", "1", **ON_OFF, parent_periph_id="1", last_value="0")
    await _setup(hass, config_entry)

    assert _domains(hass, config_entry) == {key: {"light"} for key in "12345"}


@pytest.mark.parametrize("entry_options", [{"relays_as_switch": True}])
async def test_relay_named_like_a_meter(
    hass: HomeAssistant, box: FakeEedomusBox, config_entry: MockConfigEntry
) -> None:
    """The switch platform does not make a sensor of it."""
    box.clear()
    # "conso" is one of the words that denote a consumption meter
    box.add("1", "Console", "1", **ON_OFF, last_value="100")
    box.add("2", "Meter", "26", parent_periph_id="1", last_value="12")
    await _setup(hass, config_entry)

    assert _domains(hass, config_entry) == {"1": {"switch"}}


@pytest.mark.parametrize(
    "entry_options", [{"force_light": [BATTERY_ID], "force_switch": ["42"]}]
)
async def test_impossible_override(
    hass: HomeAssistant,
    box: FakeEedomusBox,
    config_entry: MockConfigEntry,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Only a light or a switch can be forced."""
    await _setup(hass, config_entry)
    assert hass.states.get("binary_sensor.eedomus_1000007").state == "off"
    assert _domains(hass, config_entry) == DEFAULT_DOMAINS
    assert f"Peripheral {BATTERY_ID} cannot be forced" in caplog.text
    assert "Peripheral 42 cannot be forced" in caplog.text


class TestRegistry:
    """The entity keeps its object id and what the user changed."""

    @staticmethod
    def _customize(hass: HomeAssistant, entity_id: str, name: str) -> dict[str, Any]:
        """Customize an entity; return what must be found again."""
        custom = {
            "name": name,
            "icon": "mdi:lamp",
            "area_id": ar.async_get(hass).async_get_or_create(name).id,
            "labels": {lr.async_get(hass).async_create(name).label_id},
            "aliases": [name],
            "hidden_by": er.RegistryEntryHider.USER,
        }
        registry = er.async_get(hass)
        registry.async_update_entity(entity_id, **custom)
        registry.async_update_entity_options(
            entity_id, "conversation", {"should_expose": name == "First"}
        )
        return custom

    @staticmethod
    def _assert_customized(
        hass: HomeAssistant, entity_id: str, custom: dict[str, Any]
    ) -> None:
        """Check the customizations of an entity."""
        entity = er.async_get(hass).async_get(entity_id)
        assert {key: getattr(entity, key) for key in custom} == custom
        assert entity.options["conversation"] == {
            "should_expose": custom["name"] == "First"
        }
        assert hass.states.get(entity_id).name == custom["name"]

    async def test_customizations_follow(
        self,
        hass: HomeAssistant,
        init_integration: MockConfigEntry,
        entity_registry: er.EntityRegistry,
    ) -> None:
        """Both ways; the latest customizations win over the former ones."""
        device_id = entity_registry.async_get("light.eedomus_1000001").device_id
        entity_registry.async_update_entity(
            "light.eedomus_1000001", new_entity_id="light.my_lamp"
        )
        await hass.async_block_till_done()
        custom = self._customize(hass, "light.my_lamp", "First")

        await _save(hass, init_integration, relays_as_switch=True)
        self._assert_customized(hass, "switch.my_lamp", custom)
        assert entity_registry.async_get("light.my_lamp") is None
        assert entity_registry.async_get("switch.my_lamp").device_id == device_id

        entity_registry.async_update_entity(
            "switch.my_lamp", new_entity_id="switch.my_relay"
        )
        await hass.async_block_till_done()
        custom = self._customize(hass, "switch.my_relay", "Second")

        await _save(hass, init_integration, relays_as_switch=False)
        self._assert_customized(hass, "light.my_relay", custom)
        assert entity_registry.async_get("switch.my_relay") is None
        assert entity_registry.async_get("light.my_lamp") is None

    async def test_removed_customizations(
        self,
        hass: HomeAssistant,
        init_integration: MockConfigEntry,
        entity_registry: er.EntityRegistry,
    ) -> None:
        """What the user undid on the switch does not come back on the light."""
        self._customize(hass, "light.eedomus_1000001", "First")
        await _save(hass, init_integration, relays_as_switch=True)
        entity_registry.async_update_entity(
            "switch.eedomus_1000001", name=None, icon=None, area_id=None, hidden_by=None
        )
        entity_registry.async_update_entity_options(
            "switch.eedomus_1000001", "conversation", None
        )
        await _save(hass, init_integration, relays_as_switch=False)

        entity = entity_registry.async_get("light.eedomus_1000001")
        assert (entity.name, entity.icon, entity.area_id) == (None, None, None)
        assert entity.hidden_by is None
        assert "conversation" not in entity.options

    async def test_disabled_entity(
        self,
        hass: HomeAssistant,
        init_integration: MockConfigEntry,
        entity_registry: er.EntityRegistry,
    ) -> None:
        """A disabled entity stays disabled."""
        entity_registry.async_update_entity(
            "light.eedomus_1000001", disabled_by=er.RegistryEntryDisabler.USER
        )
        await hass.async_block_till_done()
        await _save(hass, init_integration, relays_as_switch=True)

        entity = entity_registry.async_get("switch.eedomus_1000001")
        assert entity.disabled_by is er.RegistryEntryDisabler.USER
        assert entity_registry.async_get("light.eedomus_1000001") is None
        assert hass.states.get("switch.eedomus_1000001") is None

    @pytest.mark.parametrize("entry_options", [{"relays_as_switch": True}])
    async def test_already_registered(
        self,
        hass: HomeAssistant,
        config_entry: MockConfigEntry,
        entity_registry: er.EntityRegistry,
    ) -> None:
        """The stale entity goes when the right one already exists."""
        unique_id = f"{config_entry.entry_id}_{RELAY_ID}"
        for domain, name in (("light", "Stale"), ("switch", "Right")):
            entity = entity_registry.async_get_or_create(
                domain, DOMAIN, unique_id, config_entry=config_entry
            )
            entity_registry.async_update_entity(entity.entity_id, name=name)
        await _setup(hass, config_entry)

        assert _domains(hass, config_entry)[RELAY_ID] == {"switch"}
        entity_id = entity_registry.async_get_entity_id("switch", DOMAIN, unique_id)
        assert entity_registry.async_get(entity_id).name == "Right"

    @pytest.mark.parametrize(
        "entry_options",
        # The automatic cleanup removes it: not what is tested here
        [{"relays_as_switch": True, "auto_cleanup": False}],
    )
    async def test_missing_peripheral(
        self,
        hass: HomeAssistant,
        box: FakeEedomusBox,
        config_entry: MockConfigEntry,
        entity_registry: er.EntityRegistry,
    ) -> None:
        """The entity of a peripheral the box does not return is kept."""
        entity = entity_registry.async_get_or_create(
            "light",
            DOMAIN,
            f"{config_entry.entry_id}_{RELAY_ID}",
            config_entry=config_entry,
        )
        box.remove(RELAY_ID)
        await _setup(hass, config_entry)

        assert entity_registry.async_get(entity.entity_id) is not None

    @pytest.mark.parametrize("failure", ["empty", "auth"])
    @pytest.mark.parametrize(
        ("action", "dimmer"),
        [
            # Told from a relay by its values only, or by its classes only
            ("periph.value_list", {"SUPPORTED_CLASSES": ""}),
            ("periph.caract", ON_OFF),
        ],
    )
    async def test_partial_answer(
        self,
        hass: HomeAssistant,
        box: FakeEedomusBox,
        init_integration: MockConfigEntry,
        action: str,
        dimmer: dict[str, Any],
        failure: str,
    ) -> None:
        """Nothing moves as long as the box does not return everything."""
        box.update(DIMMER_ID, **dimmer)
        await _save(hass, init_integration, relays_as_switch=True)
        expected = DEFAULT_DOMAINS | {RELAY_ID: {"switch"}}
        assert _domains(hass, init_integration) == expected

        box.fail(failure, action)
        await _reload(hass, init_integration)
        assert _registered(hass, init_integration) == expected

        box.recover()
        await _reload(hass, init_integration)
        assert _domains(hass, init_integration) == expected


class TestForm:
    """The options form."""

    async def test_choices(
        self, hass: HomeAssistant, init_integration: MockConfigEntry
    ) -> None:
        """The lights and switches are offered, by room then name."""
        expected = [
            MULTI_PARENT_ID,
            MULTI_CHILD_1_ID,
            MULTI_CHILD_2_ID,
            RELAY_ID,
            DIMMER_ID,
        ]
        for field in ("force_light", "force_switch"):
            assert await _choices(hass, init_integration, field) == expected

    @pytest.mark.parametrize("entry_options", [{"force_switch": ["42", RELAY_ID]}])
    async def test_stored_ids(
        self, hass: HomeAssistant, config_entry: MockConfigEntry
    ) -> None:
        """An id the box no longer returns can be saved again, or removed."""
        # Not set up: only the stored ids are known
        assert await _choices(hass, config_entry, "force_light") == []
        assert await _choices(hass, config_entry, "force_switch") == [RELAY_ID, "42"]

        await _setup(hass, config_entry)
        form = await hass.config_entries.options.async_init(config_entry.entry_id)
        (field,) = (k for k in form["data_schema"].schema if k == "force_switch")
        assert field.description == {"suggested_value": ["42", RELAY_ID]}

        for stored in (["42"], []):
            result = await _save(hass, config_entry, force_switch=stored)
            assert result["type"] is FlowResultType.CREATE_ENTRY
            assert config_entry.options["force_switch"] == stored

    async def test_conflict(
        self, hass: HomeAssistant, init_integration: MockConfigEntry
    ) -> None:
        """A peripheral in both lists is refused, without losing the input."""
        result = await _save(
            hass,
            init_integration,
            scan_interval=90,
            rename_entity_ids=True,
            force_light=[RELAY_ID, DIMMER_ID],
            force_switch=[RELAY_ID],
        )
        assert result["type"] is FlowResultType.FORM
        assert result["errors"] == {"base": "light_and_switch"}
        defaults = result["data_schema"]({})
        assert defaults["scan_interval"] == 90
        assert defaults["rename_entity_ids"] is True
        assert {
            str(field): field.description["suggested_value"]
            for field in result["data_schema"].schema
            if field.description
        } == {
            "force_light": [RELAY_ID, DIMMER_ID],
            "force_switch": [RELAY_ID],
            "force_binary_sensor": [],
            "included_peripherals": [],
            "ignored_peripherals": [],
        }
        assert "force_light" not in init_integration.options

        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {"force_switch": [RELAY_ID]}
        )
        await hass.async_block_till_done()
        assert result["type"] is FlowResultType.CREATE_ENTRY
        assert init_integration.options["force_light"] == []
        assert init_integration.options["force_switch"] == [RELAY_ID]
        assert "rename_entity_ids" not in init_integration.options
