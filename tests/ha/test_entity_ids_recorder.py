"""Renaming entity IDs with a real recorder: the history must follow."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest
from homeassistant.components.recorder import get_instance, history
from homeassistant.components.recorder.models import StatisticMeanType
from homeassistant.components.recorder.statistics import (
    async_import_statistics,
    statistics_during_period,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import recorder as recorder_helper
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)

from custom_components.eedomus.const import DOMAIN

from .fake_box import TEMPERATURE_ID, FakeEedomusBox

OLD_ID = "sensor.office_temperature"
NEW_ID = f"sensor.eedomus_{TEMPERATURE_ID}"


@pytest.fixture(autouse=True)
async def auto_enable_custom_integrations(
    hass: HomeAssistant, enable_custom_integrations: None, tmp_path: Path
) -> None:
    """Set the recorder up first: it must be there before any entity.

    The recorder_mock fixture of pytest-homeassistant-custom-component is not
    usable with Python 3.14.2: it autospecs functions whose annotations are
    only imported for type checking.
    """
    recorder_helper.async_initialize_recorder(hass)
    config = {"db_url": f"sqlite:///{tmp_path}/test.db", "commit_interval": 0}
    assert await async_setup_component(hass, "recorder", {"recorder": config})
    await hass.async_block_till_done()


@pytest.fixture
def named_entity(
    entity_registry: er.EntityRegistry, config_entry: MockConfigEntry
) -> None:
    """Register the temperature as a former release did."""
    entity_registry.async_get_or_create(
        "sensor",
        DOMAIN,
        f"{config_entry.entry_id}_{TEMPERATURE_ID}",
        config_entry=config_entry,
        suggested_object_id=OLD_ID.split(".")[1],
    )


def _import(hass: HomeAssistant, statistic_id: str, mean: float) -> None:
    """Import one hourly statistic, as the history backfill does."""
    start = dt_util.utcnow().replace(minute=0, second=0, microsecond=0)
    async_import_statistics(
        hass,
        {
            "statistic_id": statistic_id,
            "source": "recorder",
            "name": None,
            "mean_type": StatisticMeanType.ARITHMETIC,
            "has_sum": False,
            "unit_of_measurement": "°C",
            "unit_class": "temperature",
        },
        [{"start": start - timedelta(hours=3), "mean": mean}],
    )


async def _means(hass: HomeAssistant) -> dict[str, list[float]]:
    """Return the statistics of both entity_ids."""
    stats = await get_instance(hass).async_add_executor_job(
        statistics_during_period,
        hass,
        dt_util.utcnow() - timedelta(days=1),
        None,
        {OLD_ID, NEW_ID},
        "hour",
        None,
        {"mean"},
    )
    return {key: [row["mean"] for row in rows] for key, rows in stats.items()}


async def _states(hass: HomeAssistant, entity_id: str) -> list[str]:
    """Return the recorded states of an entity_id."""
    states = await get_instance(hass).async_add_executor_job(
        history.state_changes_during_period,
        hass,
        dt_util.utcnow() - timedelta(days=1),
        None,
        entity_id,
    )
    return [state.state for state in states.get(entity_id, [])]


async def _rename(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Submit the options form with the rename box ticked."""
    form = await hass.config_entries.options.async_init(entry.entry_id)
    await hass.config_entries.options.async_configure(
        form["flow_id"], {"rename_entity_ids": True}
    )
    await hass.async_block_till_done()
    await async_wait_recording_done(hass)


@pytest.mark.usefixtures("named_entity")
async def test_history_follows_the_rename(
    hass: HomeAssistant,
    box: FakeEedomusBox,
    init_integration: MockConfigEntry,
    full_refresh,
) -> None:
    """States and statistics move to the new entity_id."""
    box.update(TEMPERATURE_ID, last_value="23.1")
    await full_refresh()
    _import(hass, OLD_ID, 18.0)
    await async_wait_recording_done(hass)
    assert await _means(hass) == {OLD_ID: [18.0]}
    assert {"20.5", "23.1"} <= set(await _states(hass, OLD_ID))

    await _rename(hass, init_integration)

    assert hass.states.get(NEW_ID).state == "23.1"
    assert await _means(hass) == {NEW_ID: [18.0]}
    assert {"20.5", "23.1"} <= set(await _states(hass, NEW_ID))


@pytest.mark.usefixtures("named_entity")
async def test_existing_statistics_block_the_rename(
    hass: HomeAssistant,
    init_integration: MockConfigEntry,
    entity_registry: er.EntityRegistry,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The recorder could not move the statistics: the entity is skipped."""
    _import(hass, OLD_ID, 18.0)
    _import(hass, NEW_ID, 5.0)
    await async_wait_recording_done(hass)

    await _rename(hass, init_integration)

    assert entity_registry.async_get(OLD_ID)
    assert await _means(hass) == {OLD_ID: [18.0], NEW_ID: [5.0]}
    assert f"Not renaming {OLD_ID}: statistics already exist" in caplog.text
