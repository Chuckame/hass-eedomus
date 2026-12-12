"""Peripherals included by the user, in a real Home Assistant."""

from __future__ import annotations

import logging
from typing import Any

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.eedomus import peripheral_cleanup
from custom_components.eedomus.const import DOMAIN
from custom_components.eedomus.mapping_registry import get_mapping_registry

from .fake_box import (
    BATTERY_ID,
    DIMMER_ID,
    MULTI_CHILD_1_ID,
    MULTI_CHILD_2_ID,
    MULTI_PARENT_ID,
    RELAY_ID,
    TEMPERATURE_ID,
    FakeEedomusBox,
)
from .test_ignored_peripherals import (
    ALL,
    _coordinator,
    _devices,
    _entities,
    _logged,
    _periphs,
    _setup,
)

MULTI = {MULTI_PARENT_ID, MULTI_CHILD_1_ID, MULTI_CHILD_2_ID}


async def _save(hass: HomeAssistant, entry: MockConfigEntry, **options: Any) -> None:
    """Submit the options form, which reloads the entry."""
    form = await hass.config_entries.options.async_init(entry.entry_id)
    # A cleared selector is not submitted
    result = await hass.config_entries.options.async_configure(
        form["flow_id"], {key: value for key, value in options.items() if value}
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    for key in ("included_peripherals", "ignored_peripherals"):
        assert entry.options[key] == options.get(key, [])
    assert entry.state is ConfigEntryState.LOADED


async def _choices(
    hass: HomeAssistant, entry: MockConfigEntry, field: str = "included_peripherals"
) -> dict[str, str]:
    """Return the choices of a selector of the options form, {periph_id: label}."""
    form = await hass.config_entries.options.async_init(entry.entry_id)
    hass.config_entries.options.async_abort(form["flow_id"])
    selector = form["data_schema"].schema[field]
    return {option["value"]: option["label"] for option in selector.config["options"]}


async def _full_refresh(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Have the coordinator read everything from the box again."""
    coordinator = _coordinator(hass, entry)
    coordinator._full_refresh_needed = True
    await coordinator.async_refresh()
    await hass.async_block_till_done()


class TestIncluded:
    """Only the selected peripherals, and their children, are in Home Assistant."""

    @pytest.mark.parametrize(
        "entry_options",
        [{"history": True, "included_peripherals": [RELAY_ID, MULTI_PARENT_ID]}],
    )
    async def test_from_the_start(
        self,
        hass: HomeAssistant,
        hass_storage: dict[str, Any],
        box: FakeEedomusBox,
        config_entry: MockConfigEntry,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """The others get neither entity, device, data nor history import."""
        kept = {RELAY_ID} | MULTI
        # The import state of the time they were all there
        prefix = f"{config_entry.entry_id}_"
        hass_storage[f"{DOMAIN}.backfill_{config_entry.entry_id}"] = {
            "version": 2,
            "data": {
                "config_schema_version": 2,
                "progress": {
                    f"{prefix}{periph_id}": {"last_timestamp": 0, "completed": False}
                    for periph_id in ALL
                },
            },
        }
        with caplog.at_level(logging.INFO):
            await _setup(hass, config_entry)
        coordinator = _coordinator(hass, config_entry)

        assert "Removed" not in caplog.text
        assert coordinator.ignored_peripherals == ALL - kept
        for _ in range(2):
            assert _periphs(hass, config_entry) == kept
            assert _devices(hass, config_entry) <= kept
            assert set(coordinator.data) == kept
            assert set(coordinator.ignored_data) == ALL - kept
            assert set(coordinator._history_progress) <= kept
            assert set(coordinator._backfill_eligible_peripherals) <= kept
            # A full refresh does not bring them back
            await _full_refresh(hass, config_entry)
        await coordinator._async_partial_refresh()
        assert set(coordinator.data) == kept

        registered = {mapping["periph_id"] for mapping in get_mapping_registry()}
        assert registered == kept
        assert coordinator.box_periph_ids == ALL
        assert not [
            line
            for line in _logged(caplog, logging.WARNING)
            if any(periph_id in line for periph_id in ALL - kept)
        ]
        assert not _logged(caplog, logging.ERROR)

        # Nor does a reload
        assert await hass.config_entries.async_reload(config_entry.entry_id)
        await hass.async_block_till_done()
        assert _periphs(hass, config_entry) == kept
        assert set(_coordinator(hass, config_entry).data) == kept

    @pytest.mark.parametrize(
        ("entry_options", "kept"),
        [
            ({"included_peripherals": [MULTI_CHILD_1_ID]}, {MULTI_CHILD_1_ID}),
            (
                {
                    "included_peripherals": [MULTI_PARENT_ID, DIMMER_ID],
                    "ignored_peripherals": [MULTI_CHILD_1_ID, DIMMER_ID],
                },
                {MULTI_PARENT_ID, MULTI_CHILD_2_ID},
            ),
        ],
        ids=["child_alone", "ignored_on_top"],
    )
    async def test_children_and_ignored(
        self,
        hass: HomeAssistant,
        config_entry: MockConfigEntry,
        kept: set[str],
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """A child goes without its parent; the ignored ones stay out."""
        await _setup(hass, config_entry)
        assert _periphs(hass, config_entry) == kept
        assert set(_coordinator(hass, config_entry).data) == kept
        assert not _logged(caplog, logging.ERROR)

    @pytest.mark.parametrize("entry_options", [{"auto_cleanup": False}])
    async def test_included_then_not(
        self,
        hass: HomeAssistant,
        box: FakeEedomusBox,
        init_integration: MockConfigEntry,
        entity_registry: er.EntityRegistry,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """Saving removes all the others at once; emptying brings them back."""
        before = _entities(hass, init_integration)
        devices = _devices(hass, init_integration)
        entity_registry.async_update_entity(
            before[TEMPERATURE_ID], new_entity_id="sensor.renamed"
        )
        await hass.async_block_till_done()
        with caplog.at_level(logging.INFO):
            await _save(hass, init_integration, included_peripherals=[DIMMER_ID])

        assert _periphs(hass, init_integration) == {DIMMER_ID}
        assert _devices(hass, init_integration) == {DIMMER_ID}
        assert hass.states.get("sensor.renamed") is None
        assert f"Removed peripheral {BATTERY_ID} (Cellar motion)" in caplog.text
        assert set(box.peripherals) == ALL

        await _save(hass, init_integration)
        assert _entities(hass, init_integration) == before | {
            TEMPERATURE_ID: "sensor.renamed"
        }
        assert _devices(hass, init_integration) == devices
        assert hass.states.get("sensor.renamed").state == "20.5"
        assert not _logged(caplog, logging.ERROR)

    @pytest.mark.parametrize(
        "entry_options", [{"included_peripherals": [RELAY_ID, MULTI_PARENT_ID]}]
    )
    async def test_added_on_the_box(
        self,
        hass: HomeAssistant,
        box: FakeEedomusBox,
        init_integration: MockConfigEntry,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """A new peripheral stays out, unless it is the child of a selected one."""
        kept = {RELAY_ID} | MULTI
        box.add("42", "Widget", "26", last_value="1")
        box.add("43", "Channel 3", "26", parent_periph_id=MULTI_PARENT_ID)
        await _full_refresh(hass, init_integration)

        coordinator = _coordinator(hass, init_integration)
        assert "42" in coordinator.ignored_data
        assert "42" not in coordinator.data
        assert not [line for line in _logged(caplog, logging.WARNING) if "42" in line]
        # Known again by the next reload, like any new peripheral
        assert "43" not in coordinator.ignored_data
        assert "43, please do a reload" in caplog.text
        with caplog.at_level(logging.DEBUG):
            await coordinator._async_partial_refresh()
        assert "Unknown peripheral 42" not in caplog.text
        # Offered by the form, so that it can be selected
        assert "Widget" in (await _choices(hass, init_integration))["42"]

        assert await hass.config_entries.async_reload(init_integration.entry_id)
        await hass.async_block_till_done()
        assert _periphs(hass, init_integration) == kept | {"43"}

    @pytest.mark.parametrize("entry_options", [{"included_peripherals": [RELAY_ID]}])
    async def test_others_do_not_count_as_deleted(
        self,
        hass: HomeAssistant,
        box: FakeEedomusBox,
        init_integration: MockConfigEntry,
        caplog: pytest.LogCaptureFixture,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Deleting some of those left out is not a reason to refuse anything."""
        monkeypatch.setattr(peripheral_cleanup, "MISSING_DELAY", 0)
        box.remove(DIMMER_ID, TEMPERATURE_ID, BATTERY_ID)
        await _full_refresh(hass, init_integration)

        assert _periphs(hass, init_integration) == {RELAY_ID}
        assert "missing from the box" not in caplog.text


class TestForm:
    """The selector of the options form."""

    async def test_choices(
        self, hass: HomeAssistant, init_integration: MockConfigEntry
    ) -> None:
        """Before the ignored ones, every peripheral of the box, even left out."""
        form = await hass.config_entries.options.async_init(init_integration.entry_id)
        hass.config_entries.options.async_abort(form["flow_id"])
        fields = [str(key) for key in form["data_schema"].schema]
        assert fields.index("included_peripherals") + 1 == fields.index(
            "ignored_peripherals"
        )

        before = await _choices(hass, init_integration)
        assert before == await _choices(hass, init_integration, "ignored_peripherals")
        await _save(hass, init_integration, included_peripherals=[RELAY_ID])
        assert await _choices(hass, init_integration) == before
        # The others are no longer lights or switches to force
        assert set(await _choices(hass, init_integration, "force_light")) == {RELAY_ID}

    @pytest.mark.parametrize("entry_options", [{"included_peripherals": ["42"]}])
    async def test_selected_id_gone(
        self, hass: HomeAssistant, init_integration: MockConfigEntry
    ) -> None:
        """It is still offered, and selects nothing until it comes back."""
        assert _periphs(hass, init_integration) == set()
        choices = await _choices(hass, init_integration)
        assert set(choices) == ALL | {"42"}
        assert choices["42"] == "42"
        await _save(hass, init_integration, included_peripherals=["42", RELAY_ID])
        assert _periphs(hass, init_integration) == {RELAY_ID}
        await _save(hass, init_integration)
        assert _periphs(hass, init_integration) == ALL
