"""Removal of the peripherals deleted on the box, in a real Home Assistant."""

from __future__ import annotations

import logging
from typing import Any

import pytest
from homeassistant.components.config import device_registry as device_registry_commands
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.eedomus import (
    async_remove_config_entry_device,
    peripheral_cleanup,
)
from custom_components.eedomus.const import COORDINATOR, DOMAIN
from custom_components.eedomus.peripheral_cleanup import async_remove_peripherals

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

ALL = {
    RELAY_ID,
    DIMMER_ID,
    TEMPERATURE_ID,
    MULTI_PARENT_ID,
    MULTI_CHILD_1_ID,
    MULTI_CHILD_2_ID,
    BATTERY_ID,
    SELECT_ID,
}
# The real one: the tests do without it
DELAY = peripheral_cleanup.MISSING_DELAY
# Above 30% of the default installation
TOO_MANY = (RELAY_ID, DIMMER_ID, TEMPERATURE_ID)


@pytest.fixture(autouse=True)
def no_delay(monkeypatch: pytest.MonkeyPatch) -> None:
    """Remove the peripherals as soon as they are missing (see TestDelay)."""
    monkeypatch.setattr(peripheral_cleanup, "MISSING_DELAY", 0)


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Set a config entry up and wait for its entities."""
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def _reload(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Reload a config entry."""
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()


async def _off_and_on(
    hass: HomeAssistant, entry: MockConfigEntry, box: FakeEedomusBox, *removed: str
) -> None:
    """Remove peripherals from the box while the integration is not running."""
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    box.remove(*removed)
    await _setup(hass, entry)


def _coordinator(hass: HomeAssistant, entry: MockConfigEntry):
    """Return the coordinator of a loaded entry."""
    return hass.data[DOMAIN][entry.entry_id][COORDINATOR]


def _entities(hass: HomeAssistant, entry: MockConfigEntry) -> dict[str, str]:
    """Return {unique_id without prefix: entity_id} of the peripherals."""
    prefix = f"{entry.entry_id}_"
    return {
        entity.unique_id.removeprefix(prefix): entity.entity_id
        for entity in er.async_entries_for_config_entry(
            er.async_get(hass), entry.entry_id
        )
        if entity.unique_id.removeprefix(prefix)[0].isdigit()
    }


def _periphs(hass: HomeAssistant, entry: MockConfigEntry) -> set[str]:
    """Return the peripherals that have an entity."""
    return {key.split("_")[0] for key in _entities(hass, entry)}


def _find_device(hass: HomeAssistant, entry: MockConfigEntry, key: str):
    """Return the device having an eedomus identifier, None if there is none."""
    for device in dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id):
        if device.identifiers == {(DOMAIN, key)}:
            return device
    return None


def _device(hass: HomeAssistant, entry: MockConfigEntry, periph_id: str):
    """Return the device of a peripheral, None if there is none."""
    return _find_device(hass, entry, f"{entry.entry_id}_{periph_id}")


def _device_periphs(hass: HomeAssistant, entry: MockConfigEntry) -> set[str]:
    """Return the peripherals that have a device."""
    return {
        periph_id for periph_id in ALL if _device(hass, entry, periph_id) is not None
    }


def _problems(caplog: pytest.LogCaptureFixture) -> list[str]:
    """Return what was logged at error level."""
    return [
        record.getMessage()
        for record in caplog.get_records("setup") + caplog.get_records("call")
        if record.levelno >= logging.ERROR
    ]


def _refusals(caplog: pytest.LogCaptureFixture) -> list[str]:
    """Return the warnings about too many missing peripherals."""
    return [
        record.getMessage()
        for record in caplog.records
        if record.levelno == logging.WARNING
        and "missing from the box" in record.getMessage()
    ]


class TestRemoval:
    """A peripheral deleted on the box is removed from Home Assistant."""

    async def test_during_the_run(
        self,
        hass: HomeAssistant,
        box: FakeEedomusBox,
        init_integration: MockConfigEntry,
        full_refresh,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """Entities, states, device and data go at the next full refresh."""
        gone = [
            entity_id
            for key, entity_id in _entities(hass, init_integration).items()
            if key.startswith(BATTERY_ID)
        ]
        assert len(gone) == 3  # the motion detector, its battery and last contact
        caplog.clear()
        with caplog.at_level(logging.INFO):
            box.remove(BATTERY_ID)
            await full_refresh()

        assert _periphs(hass, init_integration) == ALL - {BATTERY_ID}
        assert all(hass.states.get(entity_id) is None for entity_id in gone)
        assert _device(hass, init_integration, BATTERY_ID) is None
        coordinator = _coordinator(hass, init_integration)
        assert set(coordinator.data) == ALL - {BATTERY_ID}
        assert BATTERY_ID not in coordinator.get_all_peripherals()
        assert BATTERY_ID not in coordinator._dynamic_peripherals
        assert f"Removed peripheral {BATTERY_ID} (Cellar motion)" in caplog.text
        assert "Removed 1 peripherals from Home Assistant" in caplog.text

        # The partial refresh no longer asks for it, nor does anything fail
        caplog.clear()
        await coordinator.async_refresh()
        await full_refresh()
        assert BATTERY_ID not in box.called("periph.caract")[-2]["periph_id"]
        assert "Removed" not in caplog.text
        assert coordinator.last_update_success
        assert not _problems(caplog)

    async def test_while_home_assistant_was_off(
        self,
        hass: HomeAssistant,
        box: FakeEedomusBox,
        init_integration: MockConfigEntry,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """The setup removes what was deleted in the meantime."""
        await _off_and_on(hass, init_integration, box, BATTERY_ID, SELECT_ID)

        assert _periphs(hass, init_integration) == ALL - {BATTERY_ID, SELECT_ID}
        assert _device_periphs(hass, init_integration).isdisjoint(
            {BATTERY_ID, SELECT_ID}
        )
        assert not _problems(caplog)

    async def test_everything_else_is_kept(
        self,
        hass: HomeAssistant,
        box: FakeEedomusBox,
        init_integration: MockConfigEntry,
        full_refresh,
        entity_registry: er.EntityRegistry,
        device_registry: dr.DeviceRegistry,
    ) -> None:
        """The box, customised entities and other config entries are kept."""
        entities = _entities(hass, init_integration)
        entity_registry.async_update_entity(
            entities[TEMPERATURE_ID],
            new_entity_id="sensor.renamed",
            name="My name",
            disabled_by=er.RegistryEntryDisabler.USER,
        )
        box_entities = {
            entity.entity_id
            for entity in er.async_entries_for_config_entry(
                entity_registry, init_integration.entry_id
            )
        } - set(entities.values())
        assert box_entities
        # Another eedomus box, having a peripheral with the same API code
        other = MockConfigEntry(domain=DOMAIN, unique_id="eedomus_other")
        other.add_to_hass(hass)
        other_device = device_registry.async_get_or_create(
            config_entry_id=other.entry_id,
            identifiers={(DOMAIN, f"{other.entry_id}_{BATTERY_ID}")},
        )
        other_entity = entity_registry.async_get_or_create(
            "binary_sensor",
            DOMAIN,
            f"{other.entry_id}_{BATTERY_ID}",
            config_entry=other,
            device_id=other_device.id,
        )
        # A helper of the user, linked to the device about to be removed
        helper = entity_registry.async_get_or_create(
            "sensor",
            "template",
            "helper",
            device_id=_device(hass, init_integration, BATTERY_ID).id,
        )
        await hass.async_block_till_done()

        box.remove(BATTERY_ID)
        await full_refresh()

        assert _periphs(hass, init_integration) == ALL - {BATTERY_ID}
        assert _device(hass, init_integration, BATTERY_ID) is None
        renamed = entity_registry.async_get("sensor.renamed")
        assert (renamed.name, renamed.disabled_by) == (
            "My name",
            er.RegistryEntryDisabler.USER,
        )
        assert box_entities <= set(entity_registry.entities)
        assert _find_device(
            hass, init_integration, f"eedomus_box_{init_integration.entry_id}"
        )
        assert device_registry.async_get(other_device.id)
        assert entity_registry.async_get(other_entity.entity_id)
        assert entity_registry.async_get(helper.entity_id).device_id is None

    async def test_peripheral_that_comes_back(
        self,
        hass: HomeAssistant,
        box: FakeEedomusBox,
        init_integration: MockConfigEntry,
        full_refresh,
        entity_registry: er.EntityRegistry,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """It is created again by a reload, as the user had customised it."""
        entity_registry.async_update_entity(
            _entities(hass, init_integration)[TEMPERATURE_ID],
            new_entity_id="sensor.renamed",
        )
        await hass.async_block_till_done()
        peripheral = box.peripherals[TEMPERATURE_ID]
        box.remove(TEMPERATURE_ID)
        await full_refresh()
        assert TEMPERATURE_ID not in _periphs(hass, init_integration)

        box.peripherals[TEMPERATURE_ID] = peripheral
        await full_refresh()
        await _reload(hass, init_integration)

        assert _periphs(hass, init_integration) == ALL
        assert hass.states.get("sensor.renamed").state == "20.5"
        assert not _problems(caplog)

    @pytest.mark.parametrize("entry_options", [{"auto_cleanup": False}])
    async def test_option_off(
        self,
        hass: HomeAssistant,
        box: FakeEedomusBox,
        init_integration: MockConfigEntry,
        full_refresh,
    ) -> None:
        """The option turns the cleanup off; turning it on catches up."""
        box.remove(BATTERY_ID)
        await full_refresh()
        await _reload(hass, init_integration)
        assert _periphs(hass, init_integration) == ALL

        # Saving the options reloads the entry
        hass.config_entries.async_update_entry(
            init_integration, options={"auto_cleanup": True}
        )
        await hass.async_block_till_done()
        assert _periphs(hass, init_integration) == ALL - {BATTERY_ID}

    @pytest.mark.parametrize("entry_options", [{"history": True}])
    async def test_history_state(
        self,
        hass: HomeAssistant,
        hass_storage: dict[str, Any],
        box: FakeEedomusBox,
        init_integration: MockConfigEntry,
        full_refresh,
    ) -> None:
        """The history sensors do not come back from the persisted state."""

        def _history_sensors() -> set[str]:
            prefix = f"{init_integration.entry_id}_eedomus_"
            return {
                entity.unique_id.removeprefix(prefix)
                for entity in er.async_entries_for_config_entry(
                    er.async_get(hass), init_integration.entry_id
                )
            } & {f"{TEMPERATURE_ID}_history", f"history_progress_{TEMPERATURE_ID}"}

        coordinator = _coordinator(hass, init_integration)
        coordinator._retry_queue[TEMPERATURE_ID] = {"retry_after": 0}
        coordinator._error_count[TEMPERATURE_ID] = 1
        coordinator._backfill_ignored.add(TEMPERATURE_ID)
        coordinator._backfill_paused.add(TEMPERATURE_ID)
        coordinator._backfill_priority.append(TEMPERATURE_ID)
        await coordinator._save_backfill_persistence()
        assert TEMPERATURE_ID in coordinator._history_progress
        assert len(_history_sensors()) == 2

        box.remove(TEMPERATURE_ID)
        await full_refresh()

        assert not _history_sensors()
        assert TEMPERATURE_ID not in coordinator._error_count
        assert not coordinator._backfill_priority
        stored = hass_storage[f"{DOMAIN}.backfill_{init_integration.entry_id}"]["data"]
        assert stored["progress"]  # that of the other peripherals
        assert TEMPERATURE_ID not in str(stored)

        await _reload(hass, init_integration)
        assert not _history_sensors()

    async def test_without_the_guards(
        self, hass: HomeAssistant, init_integration: MockConfigEntry
    ) -> None:
        """async_remove_peripherals removes what it is told to."""
        removed = await async_remove_peripherals(
            hass, init_integration, [*TOO_MANY, MULTI_PARENT_ID, "unknown"]
        )

        assert removed == {*TOO_MANY, MULTI_PARENT_ID}
        assert _periphs(hass, init_integration) == ALL - removed
        # The device of the parent still holds its children
        assert _device_periphs(hass, init_integration) == {
            MULTI_PARENT_ID,
            BATTERY_ID,
            SELECT_ID,
        }


class TestParents:
    """Children live on the device of their parent."""

    async def test_child_removed(
        self,
        hass: HomeAssistant,
        box: FakeEedomusBox,
        init_integration: MockConfigEntry,
        full_refresh,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """The parent, its device and the other child are kept."""
        box.remove(MULTI_CHILD_1_ID)
        await full_refresh()

        assert _periphs(hass, init_integration) == ALL - {MULTI_CHILD_1_ID}
        assert _device(hass, init_integration, MULTI_PARENT_ID)
        await _reload(hass, init_integration)
        assert _periphs(hass, init_integration) == ALL - {MULTI_CHILD_1_ID}
        assert not _problems(caplog)

    async def test_parent_removed(
        self,
        hass: HomeAssistant,
        box: FakeEedomusBox,
        init_integration: MockConfigEntry,
        full_refresh,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """The children are kept, and get a device of their own at reload."""
        entities = _entities(hass, init_integration)
        box.remove(MULTI_PARENT_ID)
        await full_refresh()
        box.update(MULTI_CHILD_2_ID, last_value="100")
        with caplog.at_level(logging.INFO):
            caplog.clear()
            await full_refresh()

        # Their device cannot go: they are still on it
        assert "Removed" not in caplog.text
        assert _device(hass, init_integration, MULTI_PARENT_ID)
        del entities[MULTI_PARENT_ID]
        del entities[f"{MULTI_PARENT_ID}_last_contact"]
        assert _entities(hass, init_integration) == entities
        assert hass.states.get(entities[MULTI_CHILD_2_ID]).state == "on"

        await _reload(hass, init_integration)

        # One last contact per device
        for child in (MULTI_CHILD_1_ID, MULTI_CHILD_2_ID):
            key = f"{child}_last_contact"
            entities[key] = f"sensor.eedomus_{key}"

        assert _entities(hass, init_integration) == entities
        assert hass.states.get(entities[MULTI_CHILD_2_ID]).state == "on"
        assert _device(hass, init_integration, MULTI_PARENT_ID) is None
        assert _device(hass, init_integration, MULTI_CHILD_1_ID)
        assert _device(hass, init_integration, MULTI_CHILD_2_ID)
        assert not _problems(caplog)

    async def test_parent_of_disabled_children_removed(
        self,
        hass: HomeAssistant,
        box: FakeEedomusBox,
        init_integration: MockConfigEntry,
        full_refresh,
        entity_registry: er.EntityRegistry,
    ) -> None:
        """Entities disabled by the user hold the device too."""
        entities = _entities(hass, init_integration)
        for child_id in (MULTI_CHILD_1_ID, MULTI_CHILD_2_ID):
            entity_registry.async_update_entity(
                entities[child_id], disabled_by=er.RegistryEntryDisabler.USER
            )
        await hass.async_block_till_done()
        box.remove(MULTI_PARENT_ID)
        await full_refresh()

        assert MULTI_PARENT_ID not in _periphs(hass, init_integration)
        device = _device(hass, init_integration, MULTI_PARENT_ID)
        for child_id in (MULTI_CHILD_1_ID, MULTI_CHILD_2_ID):
            entity = entity_registry.async_get(entities[child_id])
            assert entity.device_id == device.id
            assert entity.disabled_by is er.RegistryEntryDisabler.USER

    async def test_parent_and_children_removed(
        self,
        hass: HomeAssistant,
        box: FakeEedomusBox,
        config_entry: MockConfigEntry,
        init_integration: MockConfigEntry,
        full_refresh,
    ) -> None:
        """Without any of them left, the device goes."""
        for number in range(1, 4):
            box.add(f"200000{number}", f"Probe {number}", "7")
        await _reload(hass, init_integration)
        box.remove(MULTI_PARENT_ID, MULTI_CHILD_1_ID, MULTI_CHILD_2_ID)
        await full_refresh()

        assert _device(hass, init_integration, MULTI_PARENT_ID) is None

    async def test_rgbw_channel_removed(
        self,
        hass: HomeAssistant,
        box: FakeEedomusBox,
        config_entry: MockConfigEntry,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """An RGBW lamp reads its channels, and survives a missing one."""
        lamp = "3000000"
        channels = [f"300000{number}" for number in range(1, 5)]
        box.add(lamp, "Strip", "1", last_value="50")
        for channel in channels:
            box.add(channel, "Channel", "1", parent_periph_id=lamp, last_value="100")
        await _setup(hass, config_entry)
        lamp_id = _entities(hass, config_entry)[lamp]
        assert hass.states.get(lamp_id).attributes["rgbw_color"] == (255,) * 4

        box.remove(channels[1])
        coordinator = _coordinator(hass, config_entry)
        coordinator._full_refresh_needed = True
        caplog.set_level(logging.DEBUG, logger="custom_components.eedomus.light")
        await coordinator.async_refresh()
        await hass.async_block_till_done()

        assert channels[1] not in coordinator.data
        assert hass.states.get(lamp_id).attributes["rgbw_color"] == (255, 0, 255, 255)
        assert not _problems(caplog)
        await hass.config_entries.async_unload(config_entry.entry_id)


class TestGuards:
    """Nothing is removed when the list of the box is doubtful."""

    @pytest.mark.parametrize("failure", ["http_error", "empty"])
    async def test_list_not_usable(
        self,
        hass: HomeAssistant,
        box: FakeEedomusBox,
        init_integration: MockConfigEntry,
        full_refresh,
        failure: str,
    ) -> None:
        """A failed or empty periph.list removes nothing, at setup either."""
        box.remove(BATTERY_ID)
        box.fail(failure, "periph.list")
        await full_refresh()
        assert _periphs(hass, init_integration) == ALL
        await _reload(hass, init_integration)
        assert init_integration.state is ConfigEntryState.LOADED
        assert _periphs(hass, init_integration) == ALL

        box.recover()
        await full_refresh()
        assert _periphs(hass, init_integration) == ALL - {BATTERY_ID}

    async def test_not_in_the_list_but_elsewhere(
        self,
        hass: HomeAssistant,
        box: FakeEedomusBox,
        init_integration: MockConfigEntry,
        full_refresh,
    ) -> None:
        """A peripheral that another call returns still exists."""
        box.unlisted.add(RELAY_ID)
        await full_refresh()
        assert _periphs(hass, init_integration) == ALL
        await _reload(hass, init_integration)
        assert _periphs(hass, init_integration) == ALL

        # Without that other call, there is no telling
        box.fail("http_error", "periph.caract")
        await full_refresh()
        assert _periphs(hass, init_integration) == ALL

        box.recover()
        box.remove(RELAY_ID)
        await full_refresh()
        assert _periphs(hass, init_integration) == ALL - {RELAY_ID}

    async def test_box_unreachable(
        self,
        hass: HomeAssistant,
        box: FakeEedomusBox,
        init_integration: MockConfigEntry,
        full_refresh,
    ) -> None:
        """A box that does not answer removes nothing."""
        box.fail("connection")
        await full_refresh()
        await hass.config_entries.async_reload(init_integration.entry_id)
        await hass.async_block_till_done()

        assert init_integration.state is ConfigEntryState.SETUP_RETRY
        assert _periphs(hass, init_integration) == ALL

    async def test_too_many_missing(
        self,
        hass: HomeAssistant,
        box: FakeEedomusBox,
        init_integration: MockConfigEntry,
        full_refresh,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """Above 30%, nothing is removed and it is said once."""
        box.remove(*TOO_MANY)
        await full_refresh()
        await full_refresh()
        box.fail("http_error", "periph.list")
        await full_refresh()
        box.recover()
        await full_refresh()

        assert _periphs(hass, init_integration) == ALL
        assert set(_coordinator(hass, init_integration).data) == ALL
        assert len(_refusals(caplog)) == 1
        assert "3 of the 8" in _refusals(caplog)[0]

        # Another set of missing peripherals is said again
        box.remove(SELECT_ID)
        await full_refresh()
        await full_refresh()
        assert _periphs(hass, init_integration) == ALL
        assert len(_refusals(caplog)) == 2

    async def test_too_many_missing_at_setup(
        self,
        hass: HomeAssistant,
        box: FakeEedomusBox,
        init_integration: MockConfigEntry,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """The same goes for the setup."""
        await _off_and_on(hass, init_integration, box, *TOO_MANY)

        assert _periphs(hass, init_integration) == ALL
        assert len(_refusals(caplog)) == 1


class TestDelay:
    """A peripheral is removed once it has been missing for 15 minutes."""

    @pytest.fixture
    def clock(self, monkeypatch: pytest.MonkeyPatch) -> list[float]:
        """Return the time, as a list of one item to be changed."""
        clock = [1000.0]
        monkeypatch.setattr(peripheral_cleanup, "MISSING_DELAY", DELAY)
        monkeypatch.setattr(peripheral_cleanup, "monotonic", lambda: clock[0])
        return clock

    def test_default(self) -> None:
        """The other tests do without it."""
        assert DELAY == 15 * 60

    async def test_during_the_run(
        self,
        hass: HomeAssistant,
        box: FakeEedomusBox,
        init_integration: MockConfigEntry,
        full_refresh,
        clock: list[float],
    ) -> None:
        """Each peripheral has its own delay."""
        box.remove(BATTERY_ID)
        await full_refresh()
        clock[0] += 14 * 60
        box.remove(SELECT_ID)
        await full_refresh()
        assert _periphs(hass, init_integration) == ALL

        clock[0] += 60
        await full_refresh()
        assert _periphs(hass, init_integration) == ALL - {BATTERY_ID}

        clock[0] += 14 * 60
        await full_refresh()
        assert _periphs(hass, init_integration) == ALL - {BATTERY_ID, SELECT_ID}

    async def test_from_the_setup(
        self,
        hass: HomeAssistant,
        box: FakeEedomusBox,
        init_integration: MockConfigEntry,
        full_refresh,
        clock: list[float],
    ) -> None:
        """The setup removes nothing yet, whatever came before."""
        box.remove(BATTERY_ID)
        await full_refresh()
        clock[0] += 60 * 60
        await _reload(hass, init_integration)
        assert _periphs(hass, init_integration) == ALL

        clock[0] += 15 * 60
        await full_refresh()
        assert _periphs(hass, init_integration) == ALL - {BATTERY_ID}

    @pytest.mark.parametrize("interruption", ["back", "failure", "too many"])
    async def test_interrupted(
        self,
        hass: HomeAssistant,
        box: FakeEedomusBox,
        init_integration: MockConfigEntry,
        full_refresh,
        clock: list[float],
        interruption: str,
    ) -> None:
        """The delay starts again if there was a doubt in the meantime."""
        before = dict(box.peripherals)
        box.remove(BATTERY_ID)
        await full_refresh()

        clock[0] += 10 * 60
        if interruption == "back":
            box.peripherals = dict(before)
        elif interruption == "failure":
            box.fail("connection")
        else:
            box.remove(*TOO_MANY)
        await full_refresh()

        clock[0] += 10 * 60
        box.recover()
        box.peripherals = dict(before)
        box.remove(BATTERY_ID)
        await full_refresh()
        assert _periphs(hass, init_integration) == ALL

        clock[0] += 15 * 60
        await full_refresh()
        assert _periphs(hass, init_integration) == ALL - {BATTERY_ID}


class TestDeviceRemovedByTheUser:
    """Deleting a device from the user interface."""

    async def _remove(
        self, hass: HomeAssistant, entry: MockConfigEntry, periph_id: str
    ) -> bool:
        """Ask the integration whether the device can be deleted."""
        return await async_remove_config_entry_device(
            hass, entry, _device(hass, entry, periph_id)
        )

    async def test_peripheral_on_the_box(
        self, hass: HomeAssistant, init_integration: MockConfigEntry
    ) -> None:
        """The device of an existing peripheral cannot be deleted."""
        assert not await self._remove(hass, init_integration, RELAY_ID)
        assert _periphs(hass, init_integration) == ALL

    async def test_peripheral_gone(
        self,
        hass: HomeAssistant,
        box: FakeEedomusBox,
        init_integration: MockConfigEntry,
        full_refresh,
        hass_ws_client,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """The way out when too many peripherals are missing."""
        box.remove(*TOO_MANY)
        await full_refresh()
        device_registry_commands.async_setup(hass)
        client = await hass_ws_client(hass)
        for periph_id in TOO_MANY:
            await client.send_json_auto_id(
                {
                    "type": "config/device_registry/remove",
                    "device_id": _device(hass, init_integration, periph_id).id,
                }
            )
            response = await client.receive_json()
            assert response["success"], response
        await hass.async_block_till_done()

        assert _periphs(hass, init_integration) == ALL - set(TOO_MANY)
        assert _device_periphs(hass, init_integration).isdisjoint(TOO_MANY)
        await full_refresh()
        assert set(_coordinator(hass, init_integration).data) == ALL - set(TOO_MANY)
        assert not _problems(caplog)

    async def test_parent_gone_but_not_its_children(
        self,
        hass: HomeAssistant,
        box: FakeEedomusBox,
        init_integration: MockConfigEntry,
        full_refresh,
    ) -> None:
        """The device still holds entities of existing peripherals."""
        box.remove(MULTI_PARENT_ID)
        await full_refresh()

        assert not await self._remove(hass, init_integration, MULTI_PARENT_ID)
        assert MULTI_CHILD_1_ID in _periphs(hass, init_integration)

    @pytest.mark.parametrize("prefix", ["eedomus_box_", "eedomus_box_main_"])
    async def test_box(
        self,
        hass: HomeAssistant,
        init_integration: MockConfigEntry,
        prefix: str,
    ) -> None:
        """The devices of the box itself cannot be deleted."""
        device = _find_device(
            hass, init_integration, f"{prefix}{init_integration.entry_id}"
        )
        assert device
        assert not await async_remove_config_entry_device(
            hass, init_integration, device
        )

    @pytest.mark.parametrize("entry_options", [{"auto_cleanup": False}])
    async def test_list_not_usable(
        self,
        hass: HomeAssistant,
        box: FakeEedomusBox,
        init_integration: MockConfigEntry,
        full_refresh,
    ) -> None:
        """The latest usable list counts; without any, refuse."""
        box.remove(RELAY_ID)
        box.fail("http_error", "periph.list")
        await full_refresh()
        # According to the latest list, it still exists
        assert not await self._remove(hass, init_integration, RELAY_ID)
        # Not a single list since the setup
        await _reload(hass, init_integration)
        assert not await self._remove(hass, init_integration, RELAY_ID)

        box.recover()
        await full_refresh()
        box.fail("http_error", "periph.list")
        await full_refresh()
        assert await self._remove(hass, init_integration, RELAY_ID)
        assert RELAY_ID not in _periphs(hass, init_integration)

    async def test_not_loaded_or_push_only(
        self,
        hass: HomeAssistant,
        box: FakeEedomusBox,
        init_integration: MockConfigEntry,
    ) -> None:
        """Without a coordinator, refuse."""
        assert await hass.config_entries.async_unload(init_integration.entry_id)
        await hass.async_block_till_done()
        box.remove(RELAY_ID)
        assert not await self._remove(hass, init_integration, RELAY_ID)

        hass.config_entries.async_update_entry(
            init_integration, options={"api_eedomus": False, "enable_api_proxy": True}
        )
        await _setup(hass, init_integration)
        assert init_integration.state is ConfigEntryState.LOADED
        assert not await self._remove(hass, init_integration, RELAY_ID)
        assert _periphs(hass, init_integration) == ALL
