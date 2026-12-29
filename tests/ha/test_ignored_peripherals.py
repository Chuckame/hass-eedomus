"""Peripherals ignored by the user, in a real Home Assistant."""

from __future__ import annotations

import logging
from typing import Any
from unittest.mock import patch

import pytest
from homeassistant.components.light import ATTR_SUPPORTED_COLOR_MODES, ColorMode
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.eedomus import peripheral_cleanup
from custom_components.eedomus.const import COORDINATOR, DOMAIN
from custom_components.eedomus.entity import map_device_to_ha_entity
from custom_components.eedomus.mapping_registry import get_mapping_registry
from custom_components.eedomus.peripheral_cleanup import async_remove_ignored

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
# Above the 30% of the automatic cleanup
MANY = [RELAY_ID, DIMMER_ID, TEMPERATURE_ID, BATTERY_ID]
ON_OFF = {
    "value_type": "list",
    "values": [
        {"value": "0", "description": "Off", "icon": ""},
        {"value": "100", "description": "On", "icon": ""},
    ],
    "SUPPORTED_CLASSES": "37",
}


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Set a config entry up and wait for its entities."""
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def _ignore(hass: HomeAssistant, entry: MockConfigEntry, *ids: str) -> None:
    """Submit the options form, which reloads the entry."""
    form = await hass.config_entries.options.async_init(entry.entry_id)
    # A cleared selector is not submitted
    result = await hass.config_entries.options.async_configure(
        form["flow_id"], {"ignored_peripherals": list(ids)} if ids else {}
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options["ignored_peripherals"] == list(ids)
    assert entry.state is ConfigEntryState.LOADED


async def _choices(hass: HomeAssistant, entry: MockConfigEntry) -> dict[str, str]:
    """Return the choices of the options form, {periph_id: label}."""
    form = await hass.config_entries.options.async_init(entry.entry_id)
    hass.config_entries.options.async_abort(form["flow_id"])
    selector = form["data_schema"].schema["ignored_peripherals"]
    return {option["value"]: option["label"] for option in selector.config["options"]}


def _coordinator(hass: HomeAssistant, entry: MockConfigEntry):
    """Return the coordinator of a loaded entry."""
    return hass.data[DOMAIN][entry.entry_id][COORDINATOR]


def _entities(hass: HomeAssistant, entry: MockConfigEntry) -> dict[str, str]:
    """Return {unique_id without prefix: entity_id}."""
    return {
        entity.unique_id.removeprefix(f"{entry.entry_id}_"): entity.entity_id
        for entity in er.async_entries_for_config_entry(
            er.async_get(hass), entry.entry_id
        )
    }


def _periphs(hass: HomeAssistant, entry: MockConfigEntry) -> set[str]:
    """Return the peripherals that have an entity of any kind."""
    return {
        part
        for key in _entities(hass, entry)
        for part in key.split("_")
        if part.isdigit()
    }


def _devices(hass: HomeAssistant, entry: MockConfigEntry) -> set[str]:
    """Return the peripherals that have a device."""
    return {
        key.removeprefix(f"{entry.entry_id}_")
        for device in dr.async_entries_for_config_entry(
            dr.async_get(hass), entry.entry_id
        )
        for _, key in device.identifiers
        if key.startswith(f"{entry.entry_id}_")
    }


def _device_of(hass: HomeAssistant, entry: MockConfigEntry, periph_id: str) -> str:
    """Return the peripheral whose device holds the entity of a peripheral."""
    entity = er.async_get(hass).async_get(_entities(hass, entry)[periph_id])
    device = dr.async_get(hass).async_get(entity.device_id)
    ((_, key),) = device.identifiers
    return key.removeprefix(f"{entry.entry_id}_")


def _logged(caplog: pytest.LogCaptureFixture, level: int) -> list[str]:
    """Return what was logged by the integration from a given level."""
    return [
        record.getMessage()
        for record in caplog.get_records("setup") + caplog.get_records("call")
        if record.levelno >= level and record.name.startswith("custom_components.")
    ]


class TestIgnored:
    """An ignored peripheral is nowhere to be found in Home Assistant."""

    @pytest.mark.parametrize(
        "entry_options",
        [{"history": True, "ignored_peripherals": [TEMPERATURE_ID, BATTERY_ID]}],
    )
    async def test_from_the_start(
        self,
        hass: HomeAssistant,
        hass_storage: dict[str, Any],
        box: FakeEedomusBox,
        config_entry: MockConfigEntry,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """Neither entity, device, data nor history import."""
        ignored = {TEMPERATURE_ID, BATTERY_ID}
        # The import state of the time it was not ignored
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

        # It was not even created and removed at once
        assert "Removed" not in caplog.text
        for _ in range(2):
            assert _periphs(hass, config_entry) == ALL - ignored
            assert _devices(hass, config_entry).isdisjoint(ignored)
            assert set(coordinator.data) == ALL - ignored
            assert coordinator.get_all_peripherals() is coordinator.data
            assert ignored.isdisjoint(coordinator._dynamic_peripherals)
            assert ignored.isdisjoint(coordinator._backfill_eligible_peripherals)
            assert ignored.isdisjoint(coordinator._history_progress)
            # A full refresh does not bring it back
            coordinator._full_refresh_needed = True
            await coordinator.async_refresh()
            await hass.async_block_till_done()
        await coordinator._async_partial_refresh()
        assert set(coordinator.data) == ALL - ignored

        registered = {mapping["periph_id"] for mapping in get_mapping_registry()}
        assert registered == ALL - ignored
        assert coordinator.box_periph_ids == ALL
        assert not [
            line
            for line in _logged(caplog, logging.WARNING)
            if any(periph_id in line for periph_id in ignored)
        ]
        assert not _logged(caplog, logging.ERROR)
        await hass.config_entries.async_unload(config_entry.entry_id)

    @pytest.mark.parametrize("entry_options", [{"auto_cleanup": False}])
    async def test_ignored_then_not(
        self,
        hass: HomeAssistant,
        box: FakeEedomusBox,
        init_integration: MockConfigEntry,
        entity_registry: er.EntityRegistry,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """The options form removes, whatever their number, and brings back."""
        before = _entities(hass, init_integration)
        devices = _devices(hass, init_integration)
        entity_registry.async_update_entity(
            before[TEMPERATURE_ID], new_entity_id="sensor.renamed"
        )
        await hass.async_block_till_done()
        with caplog.at_level(logging.INFO):
            await _ignore(hass, init_integration, *MANY)

        assert _periphs(hass, init_integration) == ALL - set(MANY)
        assert _devices(hass, init_integration) == devices - set(MANY)
        assert hass.states.get("sensor.renamed") is None
        assert f"Removed peripheral {BATTERY_ID} (Cellar motion)" in caplog.text
        assert set(box.peripherals) == ALL

        await _ignore(hass, init_integration)
        assert _entities(hass, init_integration) == before | {
            TEMPERATURE_ID: "sensor.renamed"
        }
        assert _devices(hass, init_integration) == devices
        assert hass.states.get("sensor.renamed").state == "20.5"
        assert not _logged(caplog, logging.ERROR)

    @pytest.mark.parametrize("entry_options", [{"ignored_peripherals": ["42"]}])
    async def test_nothing_said_about_it(
        self,
        hass: HomeAssistant,
        box: FakeEedomusBox,
        config_entry: MockConfigEntry,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """Not even that there is no mapping for it."""
        box.add("42", "Widget", "9999")
        await _setup(hass, config_entry)
        assert _periphs(hass, config_entry) == ALL
        assert not [
            line
            for line in _logged(caplog, logging.WARNING)
            if "Unknown device" in line
        ]

    @pytest.mark.parametrize(
        "entry_options", [{"ignored_peripherals": [MULTI_PARENT_ID]}]
    )
    async def test_does_not_count_as_deleted(
        self,
        hass: HomeAssistant,
        box: FakeEedomusBox,
        config_entry: MockConfigEntry,
        entity_registry: er.EntityRegistry,
        device_registry: dr.DeviceRegistry,
        caplog: pytest.LogCaptureFixture,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Two deleted out of the seven kept are below the 30% of the cleanup."""
        monkeypatch.setattr(peripheral_cleanup, "MISSING_DELAY", 0)
        # The device of the ignored parent stays, for an entity of its child
        device = device_registry.async_get_or_create(
            config_entry_id=config_entry.entry_id,
            identifiers={(DOMAIN, f"{config_entry.entry_id}_{MULTI_PARENT_ID}")},
        )
        entity_registry.async_get_or_create(
            "select",
            DOMAIN,
            f"{config_entry.entry_id}_{MULTI_CHILD_1_ID}_select",
            config_entry=config_entry,
            device_id=device.id,
        )
        await _setup(hass, config_entry)
        assert MULTI_PARENT_ID in _devices(hass, config_entry)

        box.remove(MULTI_PARENT_ID, RELAY_ID, SELECT_ID)
        coordinator = _coordinator(hass, config_entry)
        coordinator._full_refresh_needed = True
        await coordinator.async_refresh()
        await hass.async_block_till_done()

        assert set(coordinator.data) == ALL - {MULTI_PARENT_ID, RELAY_ID, SELECT_ID}
        assert "missing from the box" not in caplog.text

    @pytest.mark.parametrize(
        "entry_options", [{"history": True, "ignored_peripherals": [TEMPERATURE_ID]}]
    )
    async def test_services_and_panel(
        self,
        hass: HomeAssistant,
        init_integration: MockConfigEntry,
        hass_ws_client,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """It is unknown to them, which is an answer and not a crash."""
        with pytest.raises(ServiceValidationError):
            await hass.services.async_call(
                DOMAIN,
                "set_value",
                {"device_id": TEMPERATURE_ID, "value": "1"},
                blocking=True,
            )
        assert "not found on any configured eedomus box" in caplog.text

        client = await hass_ws_client(hass)

        async def _call(command: str, **fields: Any) -> dict[str, Any]:
            await client.send_json_auto_id({"type": f"{DOMAIN}/{command}", **fields})
            return await client.receive_json()

        for command in ("get_peripherals", "get_coherence"):
            answer = await _call(command)
            assert answer["success"]
            assert {row["periph_id"] for row in answer["result"]["peripherals"]} == (
                ALL - {TEMPERATURE_ID}
            )
        for command in ("get_backfill_state", "get_box_metrics"):
            answer = await _call(command)
            assert answer["success"]
            assert TEMPERATURE_ID not in str(answer)
        for command in (
            "backfill_retry_now",
            "backfill_prioritize",
            "backfill_reset_progress",
        ):
            answer = await _call(command, periph_id=TEMPERATURE_ID)
            assert answer["error"]["code"] == "invalid_format"


class TestParents:
    """Peripherals whose parent or children are ignored."""

    @pytest.mark.parametrize(
        "entry_options", [{"ignored_peripherals": [MULTI_PARENT_ID, RELAY_ID]}]
    )
    async def test_mapping(
        self, hass: HomeAssistant, box: FakeEedomusBox, config_entry: MockConfigEntry
    ) -> None:
        """The mapping of the others does not depend on what is ignored."""
        seen = []

        def _map(device, all_devices, **kwargs):
            seen.append(set(all_devices))
            return map_device_to_ha_entity(device, all_devices, **kwargs)

        with (
            patch(
                "custom_components.eedomus.coordinator.map_device_to_ha_entity", _map
            ),
            patch("custom_components.eedomus.entity.map_device_to_ha_entity", _map),
        ):
            await _setup(hass, config_entry)
        # The initial load, then the sensors
        assert len(seen) > len(ALL)
        assert all(periph_ids == ALL for periph_ids in seen)

    async def test_parent_ignored(
        self,
        hass: HomeAssistant,
        box: FakeEedomusBox,
        init_integration: MockConfigEntry,
        entity_registry: er.EntityRegistry,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """The children live on their own device, until the parent is back."""
        before = _entities(hass, init_integration)
        devices = _devices(hass, init_integration)
        entity_registry.async_update_entity(
            before[MULTI_CHILD_2_ID], disabled_by=er.RegistryEntryDisabler.USER
        )
        await hass.async_block_till_done()
        await _ignore(hass, init_integration, MULTI_PARENT_ID)

        after = _entities(hass, init_integration)
        # One last contact per device
        contacts = {
            f"{child}_last_contact": f"sensor.eedomus_{child}_last_contact"
            for child in (MULTI_CHILD_1_ID, MULTI_CHILD_2_ID)
        }
        assert after == contacts | {
            k: v for k, v in before.items() if not k.startswith(MULTI_PARENT_ID)
        }
        for child in (MULTI_CHILD_1_ID, MULTI_CHILD_2_ID):
            assert _device_of(hass, init_integration, child) == child
        assert MULTI_PARENT_ID not in _devices(hass, init_integration)
        await hass.services.async_call(
            "switch", "turn_off", {"entity_id": after[MULTI_CHILD_1_ID]}, blocking=True
        )
        await hass.async_block_till_done()
        assert box.peripherals[MULTI_CHILD_1_ID]["last_value"] == "0"
        assert hass.states.get(after[MULTI_CHILD_1_ID]).state == "off"

        await _ignore(hass, init_integration)
        assert _entities(hass, init_integration) == before
        assert _device_of(hass, init_integration, MULTI_CHILD_1_ID) == MULTI_PARENT_ID
        # No empty device is left behind
        assert _devices(hass, init_integration) == devices
        assert not _logged(caplog, logging.ERROR)

    async def test_device_that_is_not_empty(
        self,
        hass: HomeAssistant,
        init_integration: MockConfigEntry,
        entity_registry: er.EntityRegistry,
    ) -> None:
        """The device of a child is kept for the helper the user put on it."""
        await _ignore(hass, init_integration, MULTI_PARENT_ID)
        child = entity_registry.async_get(
            _entities(hass, init_integration)[MULTI_CHILD_1_ID]
        )
        helper = entity_registry.async_get_or_create(
            "sensor", "template", "helper", device_id=child.device_id
        )
        await hass.async_block_till_done()
        await _ignore(hass, init_integration)

        assert MULTI_CHILD_1_ID in _devices(hass, init_integration)
        assert MULTI_CHILD_2_ID not in _devices(hass, init_integration)
        helper = entity_registry.async_get(helper.entity_id)
        assert helper.device_id == child.device_id

    async def test_other_empty_device(
        self,
        hass: HomeAssistant,
        init_integration: MockConfigEntry,
        entity_registry: er.EntityRegistry,
    ) -> None:
        """Only the empty devices of the children are removed."""
        entity_registry.async_remove(_entities(hass, init_integration)[TEMPERATURE_ID])
        await async_remove_ignored(
            hass, init_integration, _coordinator(hass, init_integration)
        )
        assert TEMPERATURE_ID in _devices(hass, init_integration)

    async def test_child_ignored(
        self,
        hass: HomeAssistant,
        init_integration: MockConfigEntry,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """The parent and the other child are kept, on the same device."""
        before = _entities(hass, init_integration)
        devices = _devices(hass, init_integration)
        await _ignore(hass, init_integration, MULTI_CHILD_1_ID)

        del before[MULTI_CHILD_1_ID]
        assert _entities(hass, init_integration) == before
        assert _devices(hass, init_integration) == devices
        assert not _logged(caplog, logging.ERROR)

    @staticmethod
    def _add_strip(box: FakeEedomusBox) -> None:
        """Replace the installation by a relay and a RGBW light with its meter."""
        box.remove(*(ALL - {RELAY_ID}))
        box.add("10", "Strip", "1", last_value="50", **ON_OFF)
        for key in ("11", "12", "13", "14"):
            box.add(
                key,
                f"Channel {key}",
                "1",
                parent_periph_id="10",
                last_value="100",
                **ON_OFF,
            )
        box.add("15", "Strip meter", "26", parent_periph_id="10", last_value="1")

    @pytest.mark.parametrize(
        ("entry_options", "modes"),
        [
            ({}, [ColorMode.RGBW]),
            ({"ignored_peripherals": ["15"]}, [ColorMode.RGBW]),
            ({"ignored_peripherals": ["12"]}, [ColorMode.BRIGHTNESS]),
            (
                {
                    "ignored_peripherals": ["11", "12", "13", "14"],
                    "relays_as_switch": True,
                },
                [ColorMode.BRIGHTNESS],
            ),
        ],
    )
    async def test_rgbw_channels_ignored(
        self,
        hass: HomeAssistant,
        box: FakeEedomusBox,
        config_entry: MockConfigEntry,
        modes: list[ColorMode],
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """The light loses its color, never its other features."""
        self._add_strip(box)
        await _setup(hass, config_entry)

        state = hass.states.get("light.eedomus_10")
        assert state.attributes[ATTR_SUPPORTED_COLOR_MODES] == modes
        assert state.attributes["brightness"] == 128
        assert ("has no color" in caplog.text) == (modes == [ColorMode.BRIGHTNESS])
        await hass.services.async_call(
            "light",
            "turn_off",
            {"entity_id": "light.eedomus_10"},
            blocking=True,
        )
        assert box.peripherals["10"]["last_value"] == "0"
        assert not _logged(caplog, logging.ERROR)

    @pytest.mark.parametrize(
        "entry_options", [{"ignored_peripherals": ["10"], "relays_as_switch": True}]
    )
    async def test_rgbw_light_ignored(
        self, hass: HomeAssistant, box: FakeEedomusBox, config_entry: MockConfigEntry
    ) -> None:
        """Its channels stay lights, although relays_as_switch is on."""
        self._add_strip(box)
        await _setup(hass, config_entry)

        expected = {RELAY_ID, "11", "12", "13", "14", "15"}
        assert _periphs(hass, config_entry) == expected
        for key in ("11", "12", "13", "14"):
            state = hass.states.get(f"light.eedomus_{key}")
            assert state.attributes[ATTR_SUPPORTED_COLOR_MODES] == [
                ColorMode.BRIGHTNESS
            ]
            assert _device_of(hass, config_entry, key) == key
        assert float(hass.states.get("sensor.eedomus_15").state) == 1

    @pytest.mark.parametrize(
        "entry_options", [{}, {"ignored_peripherals": ["21"]}], ids=["kept", "ignored"]
    )
    async def test_meter_ignored(
        self, hass: HomeAssistant, box: FakeEedomusBox, config_entry: MockConfigEntry
    ) -> None:
        """What is not a switch because of its child does not become one."""
        box.clear()
        box.add("20", "Compteur", "4", last_value="0", **ON_OFF)
        box.add("21", "Usage", "26", parent_periph_id="20", last_value="1")
        await _setup(hass, config_entry)

        assert hass.states.get("switch.eedomus_20") is None

    @pytest.mark.parametrize(
        ("entry_options", "temperature"),
        [({}, 18), ({"ignored_peripherals": ["31"]}, None)],
    )
    async def test_temperature_of_a_thermostat_ignored(
        self,
        hass: HomeAssistant,
        box: FakeEedomusBox,
        config_entry: MockConfigEntry,
        temperature: float | None,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """The thermostat works without it."""
        box.remove(*(ALL - {RELAY_ID, DIMMER_ID}))
        box.add("30", "Thermostat", "15", last_value="21")
        box.add("31", "Room", "7", parent_periph_id="30", last_value="18")
        await _setup(hass, config_entry)

        state = hass.states.get("climate.eedomus_30")
        assert state.attributes["current_temperature"] == temperature
        assert state.attributes["temperature"] == 21
        assert not _logged(caplog, logging.ERROR)


class TestForm:
    """The selector of the options form."""

    async def test_choices(
        self, hass: HomeAssistant, init_integration: MockConfigEntry
    ) -> None:
        """All the peripherals are offered, the ignored ones at their place."""
        before = await _choices(hass, init_integration)
        assert list(before) == [
            BATTERY_ID,
            MULTI_PARENT_ID,
            MULTI_CHILD_1_ID,
            MULTI_CHILD_2_ID,
            RELAY_ID,
            SELECT_ID,
            DIMMER_ID,
            TEMPERATURE_ID,
        ]
        assert before[BATTERY_ID] == f"Cellar motion — Cellar — {BATTERY_ID}"

        await _ignore(hass, init_integration, MULTI_CHILD_1_ID, BATTERY_ID)
        after = await _choices(hass, init_integration)
        assert list(after.items()) == list(before.items())

    @pytest.mark.parametrize(
        "entry_options", [{"ignored_peripherals": ["42", RELAY_ID]}]
    )
    async def test_stored_ids(
        self,
        hass: HomeAssistant,
        box: FakeEedomusBox,
        init_integration: MockConfigEntry,
    ) -> None:
        """An id that left the box can be saved again, or removed."""
        choices = await _choices(hass, init_integration)
        assert set(choices) == ALL | {"42"}
        assert choices["42"] == "42"
        await _ignore(hass, init_integration, "42")
        await _ignore(hass, init_integration)

    @pytest.mark.parametrize("entry_options", [{"ignored_peripherals": [RELAY_ID]}])
    async def test_box_unreachable(
        self, hass: HomeAssistant, box: FakeEedomusBox, config_entry: MockConfigEntry
    ) -> None:
        """Only the stored ids are known, and can be saved."""
        box.fail("connection")
        await _setup(hass, config_entry)
        assert config_entry.state is ConfigEntryState.SETUP_RETRY

        assert list(await _choices(hass, config_entry)) == [RELAY_ID]
        form = await hass.config_entries.options.async_init(config_entry.entry_id)
        (field,) = (k for k in form["data_schema"].schema if k == "ignored_peripherals")
        assert field.description == {"suggested_value": [RELAY_ID]}
        box.recover()
        await hass.config_entries.options.async_configure(
            form["flow_id"], {"ignored_peripherals": [RELAY_ID]}
        )
        # Home Assistant tries again by itself after a while
        assert await hass.config_entries.async_reload(config_entry.entry_id)
        await hass.async_block_till_done()
        assert _periphs(hass, config_entry) == ALL - {RELAY_ID}

    @pytest.mark.parametrize(
        "entry_options",
        [
            {
                "api_eedomus": False,
                "enable_api_proxy": True,
                "ignored_peripherals": [RELAY_ID],
            }
        ],
    )
    async def test_push_only(
        self, hass: HomeAssistant, config_entry: MockConfigEntry
    ) -> None:
        """Without a coordinator, the same goes."""
        await _setup(hass, config_entry)
        assert list(await _choices(hass, config_entry)) == [RELAY_ID]
        await _ignore(hass, config_entry, RELAY_ID)
        await _ignore(hass, config_entry)
