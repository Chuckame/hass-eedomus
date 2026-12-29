"""Entity IDs based on the eedomus API code, in a real Home Assistant."""

from __future__ import annotations

import asyncio
from typing import Any
from unittest.mock import patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.eedomus.const import DOMAIN

from .fake_box import (
    BATTERY_ID,
    DIMMER_ID,
    MULTI_CHILD_1_ID,
    MULTI_CHILD_2_ID,
    MULTI_PARENT_ID,
    RELAY_ID,
    SELECT_ID,
    TEMPERATURE_ID,
    FakeEedomusBox,
)

THERMOSTAT_ID = "1000009"

# (domain, unique_id without the config entry prefix): (entity_id, name)
EXPECTED = {
    ("light", RELAY_ID): ("light.eedomus_1000001", "Hallway ceiling"),
    ("light", DIMMER_ID): ("light.eedomus_1000002", "Living room spots"),
    ("sensor", TEMPERATURE_ID): ("sensor.eedomus_1000003", "Office temperature"),
    ("switch", MULTI_PARENT_ID): ("switch.eedomus_1000004", "Double relay"),
    # The name starts with the one of the device: Home Assistant shows the rest
    # with a capital letter.
    ("switch", MULTI_CHILD_1_ID): ("switch.eedomus_1000005", "Double relay Channel 1"),
    ("switch", MULTI_CHILD_2_ID): ("switch.eedomus_1000006", "Double relay Channel 2"),
    ("binary_sensor", BATTERY_ID): ("binary_sensor.eedomus_1000007", "Cellar motion"),
    ("sensor", f"{BATTERY_ID}_battery"): (
        "sensor.eedomus_1000007_battery",
        "Cellar motion Battery",
    ),
    ("select", f"{SELECT_ID}_select"): ("select.eedomus_1000008", "Evening scene"),
    ("climate", f"{THERMOSTAT_ID}_climate"): (
        "climate.eedomus_1000009",
        "Office thermostat",
    ),
    **{
        ("sensor", f"{periph_id}_last_contact"): (
            f"sensor.eedomus_{periph_id}_last_contact",
            f"{name} Last contact",
        )
        for periph_id, name in (
            (RELAY_ID, "Hallway ceiling"),
            (DIMMER_ID, "Living room spots"),
            (MULTI_PARENT_ID, "Double relay"),
            (BATTERY_ID, "Cellar motion"),
        )
    },
}
# The entity_ids given by the former releases, based on the names
OLD_IDS = {
    key: f"{key[0]}.{name.lower().replace(' ', '_')}"
    for key, (_, name) in EXPECTED.items()
}
NEW_IDS = {key: entity_id for key, (entity_id, _) in EXPECTED.items()}


@pytest.fixture
def box(box: FakeEedomusBox) -> FakeEedomusBox:
    """Add a thermostat, so that every suffix of unique_id is represented."""
    box.add(
        THERMOSTAT_ID,
        "Office thermostat",
        "15",
        unit="°C",
        last_value="19",
        values=[{"value": "19", "description": "19", "icon": ""}],
    )
    return box


@pytest.fixture
def named_entities(
    entity_registry: er.EntityRegistry, config_entry: MockConfigEntry
) -> None:
    """Register the entities as a former release did, before the setup."""
    for (domain, key), entity_id in OLD_IDS.items():
        entity_registry.async_get_or_create(
            domain,
            DOMAIN,
            f"{config_entry.entry_id}_{key}",
            config_entry=config_entry,
            suggested_object_id=entity_id.split(".")[1],
        )


def _entity_ids(hass: HomeAssistant, entry: MockConfigEntry) -> dict:
    """Return the entity_ids of the entities of the peripherals."""
    prefix = f"{entry.entry_id}_"
    return {
        (entity.domain, entity.unique_id.removeprefix(prefix)): entity.entity_id
        for entity in er.async_entries_for_config_entry(
            er.async_get(hass), entry.entry_id
        )
        if not entity.unique_id.startswith(f"{prefix}eedomus_")
    }


async def _rename(hass: HomeAssistant, entry: MockConfigEntry, **options: Any) -> None:
    """Submit the options form with the rename box ticked."""
    form = await hass.config_entries.options.async_init(entry.entry_id)
    # The box is unticked every time the form opens
    assert form["data_schema"]({})["rename_entity_ids"] is False
    result = await hass.config_entries.options.async_configure(
        form["flow_id"], {"rename_entity_ids": True, **options}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()


async def test_new_entities(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """New entities get the API code in their ID and keep the eedomus name."""
    assert _entity_ids(hass, init_integration) == NEW_IDS
    for entity_id, name in EXPECTED.values():
        assert hass.states.get(entity_id).name == name
    # Home Assistant reports a misused or deprecated entity_id suggestion
    assert "entity ID" not in caplog.text


@pytest.mark.parametrize("entry_options", [{"history": True}])
async def test_new_history_entities(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    entity_registry: er.EntityRegistry,
) -> None:
    """The history sensors of a peripheral get it too, not the box-wide ones."""
    prefix = f"{init_integration.entry_id}_eedomus"
    for unique_id, entity_id in {
        f"{prefix}_{RELAY_ID}_history": f"sensor.eedomus_{RELAY_ID}_history",
        f"{prefix}_history_progress_{RELAY_ID}": (
            f"sensor.eedomus_{RELAY_ID}_history_progress"
        ),
        f"{prefix}_history_progress_global": (
            "sensor.box_eedomus_eedomus_history_retrieval_progress"
        ),
    }.items():
        registered = entity_registry.async_get_entity_id("sensor", DOMAIN, unique_id)
        assert registered == entity_id


async def test_registered_entities_keep_their_id(
    hass: HomeAssistant, named_entities: None, init_integration: MockConfigEntry
) -> None:
    """Upgrading does not touch the entities already in the registry."""
    assert _entity_ids(hass, init_integration) == OLD_IDS


async def test_peripheral_renamed_on_the_box(
    hass: HomeAssistant, box: FakeEedomusBox, init_integration: MockConfigEntry
) -> None:
    """A peripheral renamed on the box keeps its entity_id."""
    box.update(RELAY_ID, name="Corridor")
    assert await hass.config_entries.async_reload(init_integration.entry_id)
    await hass.async_block_till_done()

    assert _entity_ids(hass, init_integration) == NEW_IDS
    assert hass.states.get("light.eedomus_1000001").name == "Corridor"


async def test_channels_share_the_device_of_their_parent(
    init_integration: MockConfigEntry, entity_registry: er.EntityRegistry
) -> None:
    """Each channel has its own API code in its ID, but no device of its own."""
    devices = {
        entity_registry.async_get(f"switch.eedomus_{periph_id}").device_id
        for periph_id in (MULTI_PARENT_ID, MULTI_CHILD_1_ID, MULTI_CHILD_2_ID)
    }
    assert len(devices) == 1
    assert devices != {None}


async def test_two_boxes_with_the_same_code(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    entry_data: dict[str, Any],
) -> None:
    """Home Assistant tells apart the same API code on two boxes."""
    other = MockConfigEntry(
        domain=DOMAIN, unique_id="eedomus_other", version=5, data=entry_data
    )
    other.add_to_hass(hass)
    assert await hass.config_entries.async_setup(other.entry_id)
    await hass.async_block_till_done()

    assert _entity_ids(hass, other) == {k: f"{v}_2" for k, v in NEW_IDS.items()}
    assert _entity_ids(hass, init_integration) == NEW_IDS
    assert await hass.config_entries.async_unload(other.entry_id)


@pytest.mark.usefixtures("named_entities")
class TestRename:
    """The rename action of the options form."""

    async def test_rename_and_save(
        self,
        hass: HomeAssistant,
        init_integration: MockConfigEntry,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """Entities are renamed, options saved, and the reload goes well."""
        await _rename(hass, init_integration, scan_interval=90)

        assert _entity_ids(hass, init_integration) == NEW_IDS
        assert init_integration.state is ConfigEntryState.LOADED
        assert init_integration.options["scan_interval"] == 90
        assert "rename_entity_ids" not in init_integration.options
        for key, (entity_id, name) in EXPECTED.items():
            state = hass.states.get(entity_id)
            assert state.name == name
            assert not state.attributes.get("restored")
            assert hass.states.get(OLD_IDS[key]) is None
        assert "ignoring" not in caplog.text
        assert "Renamed light.hallway_ceiling to light.eedomus_1000001" in caplog.text
        assert "Renamed 14 of the 14 entities" in caplog.text

    async def test_reload_waits_for_slow_entities(
        self,
        hass: HomeAssistant,
        init_integration: MockConfigEntry,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """An entity still being re-added is not caught by the reload.

        The thermostat reads a file when it is added. Without waiting for it,
        its late state made the reload refuse the new thermostat.
        """

        async def _slow_load(hass: HomeAssistant) -> dict:
            # Long enough to last until the reload removes the entity
            for _ in range(1000):
                if hass.states.get("climate.eedomus_1000009"):
                    break
                await asyncio.sleep(0)
            return {}

        with patch(
            "custom_components.eedomus.device_mapping.load_custom_yaml_mappings_async",
            _slow_load,
        ):
            await _rename(hass, init_integration, scan_interval=90)

        assert hass.states.get("climate.eedomus_1000009").state == "heat"
        assert "ignoring climate.eedomus_1000009" not in caplog.text

    async def test_rename_without_reload(
        self,
        hass: HomeAssistant,
        box: FakeEedomusBox,
        init_integration: MockConfigEntry,
        full_refresh,
    ) -> None:
        """Renamed entities stay alive when no option changed."""
        hass.config_entries.async_update_entry(
            init_integration,
            options=init_integration.options | {"enable_panel": False},
        )
        form = await hass.config_entries.options.async_init(init_integration.entry_id)
        await hass.config_entries.options.async_configure(form["flow_id"], {})
        await hass.async_block_till_done()

        with patch.object(hass.config_entries, "async_reload") as reload:
            await _rename(hass, init_integration)
        reload.assert_not_called()

        assert _entity_ids(hass, init_integration) == NEW_IDS
        box.update(TEMPERATURE_ID, last_value="23.1")
        await full_refresh()
        assert hass.states.get("sensor.eedomus_1000003").state == "23.1"
        assert hass.states.get("sensor.office_temperature") is None

    async def test_idempotent(
        self,
        hass: HomeAssistant,
        init_integration: MockConfigEntry,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """Renaming again does nothing."""
        await _rename(hass, init_integration)
        caplog.clear()
        await _rename(hass, init_integration)

        assert _entity_ids(hass, init_integration) == NEW_IDS
        assert "Renamed 0 of the 0 entities" in caplog.text
        assert "Not renaming" not in caplog.text

    async def test_target_already_taken(
        self,
        hass: HomeAssistant,
        entity_registry: er.EntityRegistry,
        init_integration: MockConfigEntry,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """An entity_id used by something else, registered or not, is skipped."""
        entity_registry.async_get_or_create(
            "light", "other", "x", suggested_object_id="eedomus_1000001"
        )
        hass.states.async_set("sensor.eedomus_1000003", "1")

        await _rename(hass, init_integration)

        kept = {("light", RELAY_ID), ("sensor", TEMPERATURE_ID)}
        assert _entity_ids(hass, init_integration) == NEW_IDS | {
            key: OLD_IDS[key] for key in kept
        }
        assert "Not renaming light.hallway_ceiling" in caplog.text
        assert "Not renaming sensor.office_temperature" in caplog.text

    async def test_unknown_unique_ids_are_skipped(
        self,
        hass: HomeAssistant,
        entity_registry: er.EntityRegistry,
        init_integration: MockConfigEntry,
    ) -> None:
        """Legacy unique_ids and those of another platform are left alone."""
        legacy = entity_registry.async_get_or_create(
            "scene", DOMAIN, f"{RELAY_ID}_scene", config_entry=init_integration
        )
        bare = entity_registry.async_get_or_create(
            "sensor", DOMAIN, RELAY_ID, config_entry=init_integration
        )
        await _rename(hass, init_integration)

        for entity in (legacy, bare):
            assert entity_registry.async_get(entity.entity_id).id == entity.id

    async def test_one_failure_does_not_stop_the_others(
        self,
        hass: HomeAssistant,
        init_integration: MockConfigEntry,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """The other entities are renamed, and the options saved."""
        real = er.EntityRegistry.async_update_entity

        def _update(registry, entity_id, **kwargs):
            if entity_id == "light.hallway_ceiling" and "new_entity_id" in kwargs:
                raise RuntimeError("boom")
            return real(registry, entity_id, **kwargs)

        with patch.object(er.EntityRegistry, "async_update_entity", _update):
            await _rename(hass, init_integration, scan_interval=90)

        failed = ("light", RELAY_ID)
        assert _entity_ids(hass, init_integration) == NEW_IDS | {
            failed: OLD_IDS[failed]
        }
        assert init_integration.options["scan_interval"] == 90
        assert "Failed to rename light.hallway_ceiling" in caplog.text

    async def test_total_failure_still_saves(
        self, hass: HomeAssistant, init_integration: MockConfigEntry
    ) -> None:
        """An unexpected error does not lose the options."""
        with patch(
            "custom_components.eedomus.options_flow.async_rename_entity_ids",
            side_effect=RuntimeError("boom"),
        ):
            await _rename(hass, init_integration, scan_interval=90)

        assert init_integration.options["scan_interval"] == 90
        assert "rename_entity_ids" not in init_integration.options
