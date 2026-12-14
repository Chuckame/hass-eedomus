"""The areas of the eedomus rooms, chosen in the config and reconfigure flows."""

from __future__ import annotations

from collections.abc import Generator
from typing import Any
from unittest.mock import patch

import pytest
from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.eedomus.const import DOMAIN

from .fake_box import (
    BATTERY_ID,
    DIMMER_ID,
    RELAY_ID,
    ROOM_IDS,
    SELECT_ID,
    TEMPERATURE_ID,
    FakeEedomusBox,
)
from .flow_helpers import submit_rooms, suggested_rooms

ROOMS = ["Cellar", "Garage", "Hallway", "Living room", "Office"]


@pytest.fixture(autouse=True)
def no_rate_limit() -> Generator[None]:
    """Do not wait between the requests of the connection test."""
    with patch(
        "custom_components.eedomus.eedomus_client.DEFAULT_MIN_REQUEST_DELAY", 0.0
    ):
        yield


def _device(hass: HomeAssistant, entry: MockConfigEntry, periph_id: str):
    """Return the device of a peripheral."""
    identifier = (DOMAIN, f"{entry.entry_id}_{periph_id}")
    registry = dr.async_get(hass)
    for device in dr.async_entries_for_config_entry(registry, entry.entry_id):
        if identifier in device.identifiers:
            return device
    raise AssertionError(f"no device for {periph_id}")


def _area(hass: HomeAssistant, entry: MockConfigEntry, periph_id: str) -> str | None:
    """Return the name of the area of the device of a peripheral."""
    area_id = _device(hass, entry, periph_id).area_id
    return ar.async_get(hass).async_get_area(area_id).name if area_id else None


def _new_area(hass: HomeAssistant, name: str) -> str:
    """Create an area; return its id."""
    return ar.async_get(hass).async_create(name).id


async def _config_flow_rooms(hass: HomeAssistant, box: FakeEedomusBox) -> dict:
    """Fill the connection step of the config flow; return the next step."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    return await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "api_host": box.host,
            "api_user": box.api_user,
            "api_secret": box.api_secret,
            "api_eedomus": True,
            "enable_api_proxy": False,
            "history": False,
            "min_request_delay": 0.1,
        },
    )


async def _reconfigure(
    hass: HomeAssistant, entry: MockConfigEntry, rooms: dict[str, str | None]
) -> dict[str, Any]:
    """Reconfigure with the same settings, changing some rooms of the form.

    The other rooms are submitted as the form suggests them; None empties one.
    """
    form = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        form["flow_id"],
        {
            "api_host": entry.data["api_host"],
            "api_user": entry.data["api_user"],
            "api_eedomus": True,
            "enable_api_proxy": False,
        },
    )
    assert result["step_id"] == "rooms"
    fields = suggested_rooms(result) | rooms
    result = await submit_rooms(
        hass, result, {field: area for field, area in fields.items() if area}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    return result


class TestConfigFlow:
    """The rooms step that follows the connection."""

    async def test_lists_the_rooms_of_the_box(
        self, hass: HomeAssistant, box: FakeEedomusBox
    ) -> None:
        """One field per named room, sorted; existing areas are suggested."""
        office = _new_area(hass, "office")

        result = await _config_flow_rooms(hass, box)

        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "rooms"
        assert [str(key) for key in result["data_schema"].schema] == ROOMS
        assert suggested_rooms(result) == {"Office": office}

    async def test_rooms_with_the_same_name(
        self, hass: HomeAssistant, box: FakeEedomusBox
    ) -> None:
        """Two rooms of the same name are told apart by their id."""
        box.update(BATTERY_ID, room_id="16", room_name="Garage")

        result = await _config_flow_rooms(hass, box)

        fields = [str(key) for key in result["data_schema"].schema]
        assert fields == [
            "Garage (14)",
            "Garage (16)",
            "Hallway",
            "Living room",
            "Office",
        ]

    async def test_chosen_areas_apply_to_the_new_devices(
        self, hass: HomeAssistant, box: FakeEedomusBox
    ) -> None:
        """A mapped room goes to its area; the others to the area of their name."""
        entrance = _new_area(hass, "Entrance")
        result = await _config_flow_rooms(hass, box)

        result = await submit_rooms(hass, result, {"Hallway": entrance})

        assert result["type"] is FlowResultType.CREATE_ENTRY
        entry = result["result"]
        assert entry.state is ConfigEntryState.LOADED
        assert entry.options == {"room_areas": {ROOM_IDS["Hallway"]: entrance}}
        assert _area(hass, entry, RELAY_ID) == "Entrance"
        assert _area(hass, entry, TEMPERATURE_ID) == "Office"
        names = {area.name for area in ar.async_get(hass).async_list_areas()}
        assert "Hallway" not in names

    async def test_unreadable_rooms_skip_the_step(
        self, hass: HomeAssistant, box: FakeEedomusBox
    ) -> None:
        """When the box does not give its rooms, the entry is created as before."""
        box.fail("connection", "periph.list")

        result = await _config_flow_rooms(hass, box)

        assert result["type"] is FlowResultType.CREATE_ENTRY
        assert result["options"] == {}
        box.recover()


class TestSetup:
    """The mapping stored in the options."""

    async def test_mapping_wins_over_create_areas(
        self, hass: HomeAssistant, config_entry: MockConfigEntry
    ) -> None:
        """A mapped room has its area even when the rooms make no area."""
        entrance = _new_area(hass, "Entrance")
        hass.config_entries.async_update_entry(
            config_entry,
            options={
                "create_areas": False,
                "room_areas": {ROOM_IDS["Hallway"]: entrance},
            },
        )

        assert await hass.config_entries.async_setup(config_entry.entry_id)
        await hass.async_block_till_done()

        assert _area(hass, config_entry, RELAY_ID) == "Entrance"
        assert _area(hass, config_entry, TEMPERATURE_ID) is None

    async def test_deleted_area_falls_back_to_the_room(
        self, hass: HomeAssistant, config_entry: MockConfigEntry
    ) -> None:
        """A mapped area deleted since then is ignored."""
        hass.config_entries.async_update_entry(
            config_entry, options={"room_areas": {ROOM_IDS["Hallway"]: "deleted"}}
        )

        assert await hass.config_entries.async_setup(config_entry.entry_id)
        await hass.async_block_till_done()

        assert _area(hass, config_entry, RELAY_ID) == "Hallway"


class TestReconfigure:
    """Changing the area of a room moves its devices, not the user's choices."""

    async def test_changed_rooms_move_their_devices(
        self, hass: HomeAssistant, init_integration: MockConfigEntry
    ) -> None:
        """The devices still in the former area follow; the others stay."""
        entrance = _new_area(hass, "Entrance")
        lounge = _new_area(hass, "Lounge")
        bedroom = _new_area(hass, "Bedroom")
        dr.async_get(hass).async_update_device(
            _device(hass, init_integration, DIMMER_ID).id, area_id=bedroom
        )

        await _reconfigure(
            hass, init_integration, {"Hallway": entrance, "Living room": lounge}
        )

        assert init_integration.options["room_areas"][ROOM_IDS["Hallway"]] == entrance
        assert _area(hass, init_integration, RELAY_ID) == "Entrance"
        assert _area(hass, init_integration, SELECT_ID) == "Lounge"
        assert _area(hass, init_integration, DIMMER_ID) == "Bedroom"
        assert _area(hass, init_integration, TEMPERATURE_ID) == "Office"

    async def test_unchanged_rooms_move_nothing(
        self, hass: HomeAssistant, init_integration: MockConfigEntry
    ) -> None:
        """A device the user took out of its area stays out of it."""
        device = _device(hass, init_integration, TEMPERATURE_ID)
        dr.async_get(hass).async_update_device(device.id, area_id=None)

        await _reconfigure(hass, init_integration, {})

        assert _area(hass, init_integration, TEMPERATURE_ID) is None
        assert _area(hass, init_integration, RELAY_ID) == "Hallway"

    async def test_device_without_area_follows_its_room(
        self, hass: HomeAssistant, init_integration: MockConfigEntry
    ) -> None:
        """Mapping a room places its devices that have no area."""
        study = _new_area(hass, "Study")
        device = _device(hass, init_integration, TEMPERATURE_ID)
        dr.async_get(hass).async_update_device(device.id, area_id=None)

        await _reconfigure(hass, init_integration, {"Office": study})

        assert _area(hass, init_integration, TEMPERATURE_ID) == "Study"

    async def test_emptied_rooms_keep_their_devices(
        self, hass: HomeAssistant, init_integration: MockConfigEntry
    ) -> None:
        """Emptying a room never takes its devices out of their area."""
        await _reconfigure(hass, init_integration, dict.fromkeys(ROOMS))

        assert init_integration.options["room_areas"] == {}
        assert _area(hass, init_integration, RELAY_ID) == "Hallway"
        assert _area(hass, init_integration, BATTERY_ID) == "Cellar"
