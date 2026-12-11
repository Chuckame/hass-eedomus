"""Fast polling and full refresh in a real Home Assistant."""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

import pytest
from homeassistant.const import EVENT_STATE_CHANGED, STATE_UNAVAILABLE
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.eedomus.const import COORDINATOR, DOMAIN
from custom_components.eedomus.coordinator import (
    FULL_REFRESH_INTERVAL,
    OUTAGE_GRACE,
    EedomusDataUpdateCoordinator,
)

from .fake_box import (
    BATTERY_ID,
    RELAY_ID,
    SELECT_ID,
    TEMPERATURE_ID,
    FakeEedomusBox,
)

FULL = ["periph.list", "periph.value_list", "periph.caract"]
FAST = ["periph.caract"]


@pytest.fixture
def coordinator(
    hass: HomeAssistant, init_integration: MockConfigEntry
) -> EedomusDataUpdateCoordinator:
    """Return the coordinator of the integration."""
    return hass.data[DOMAIN][init_integration.entry_id][COORDINATOR]


@pytest.fixture
def poll(hass: HomeAssistant, box: FakeEedomusBox, coordinator):
    """Return a function polling once; it returns the requests received."""

    async def _poll() -> list[str]:
        box.calls.clear()
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        return [action for action, _ in box.calls]

    return _poll


def _state(hass: HomeAssistant, domain: str, periph_id: str):
    """Return the state of the main entity of a peripheral."""
    return hass.states.get(f"{domain}.eedomus_{periph_id}")


def _elapse(coordinator: EedomusDataUpdateCoordinator, seconds: float) -> None:
    """Make the latest full refresh older."""
    coordinator._last_full_refresh -= seconds


def _outlast(coordinator: EedomusDataUpdateCoordinator, seconds: float) -> None:
    """Make the outage in progress older."""
    if coordinator._failing_since is not None:
        coordinator._failing_since -= seconds


async def test_one_request_per_poll(
    hass: HomeAssistant, box: FakeEedomusBox, coordinator, poll
) -> None:
    """A poll reads every peripheral at once, sensors included."""
    box.update(TEMPERATURE_ID, last_value="23.5")
    box.update(RELAY_ID, last_value="100")
    assert await poll() == FAST
    assert _state(hass, "sensor", TEMPERATURE_ID).state == "23.5"
    assert _state(hass, "light", RELAY_ID).state == "on"


async def test_full_refresh_about_every_ten_minutes(
    hass: HomeAssistant, coordinator, poll
) -> None:
    """Whatever the polling interval, and at the second poll by default."""
    _elapse(coordinator, 300)
    assert await poll() == FAST
    _elapse(coordinator, 300)
    assert await poll() == FULL
    assert await poll() == FAST


async def test_failed_full_refresh_is_not_repeated(
    hass: HomeAssistant, box: FakeEedomusBox, coordinator, poll
) -> None:
    """A box that is down gets a single request per poll."""
    box.fail("connection")
    _elapse(coordinator, FULL_REFRESH_INTERVAL)
    assert await poll() == FULL
    assert await poll() == FAST
    box.recover()
    await poll()
    assert _state(hass, "light", RELAY_ID).state == "off"


async def test_refresh_service(hass: HomeAssistant, box: FakeEedomusBox, coordinator):
    """The service is a full refresh."""
    box.calls.clear()
    await hass.services.async_call(DOMAIN, "refresh", blocking=True)
    # Home Assistant spaces out the refreshes on request
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=11))
    await hass.async_block_till_done()
    assert [action for action, _ in box.calls] == FULL


async def test_full_refresh_updates_everything(
    hass: HomeAssistant, box: FakeEedomusBox, full_refresh, coordinator
) -> None:
    """The options of a select, the battery, the room and the name are fresh."""
    values = box.peripherals[SELECT_ID]["values"]
    values.append({"value": "3", "description": "Party", "icon": ""})
    box.update(SELECT_ID, room_name="Dining room", icon="other.png")
    box.update(BATTERY_ID, battery="12")
    icon = coordinator.data[SELECT_ID]["icon"]
    mapping = {
        periph_id: (periph["ha_entity"], periph["ha_subtype"])
        for periph_id, periph in coordinator.data.items()
    }
    await full_refresh()

    assert _state(hass, "select", SELECT_ID).attributes["options"][-1] == "Party"
    assert coordinator.data[SELECT_ID]["room_name"] == "Dining room"
    assert hass.states.get(f"sensor.eedomus_{BATTERY_ID}_battery").state == "12"
    # What the mapping sets is left alone
    assert coordinator.data[SELECT_ID]["icon"] == icon
    for periph_id, periph in coordinator.data.items():
        assert (periph["ha_entity"], periph["ha_subtype"]) == mapping[periph_id]


async def test_single_peripheral(
    hass: HomeAssistant, box: FakeEedomusBox, coordinator, poll
) -> None:
    """The box may answer with an object instead of a list."""
    box.update(RELAY_ID, last_value="100")
    body = box._caract(box.peripherals[RELAY_ID], False)
    box._dispatch = lambda *args: box._json(body=body)
    await poll()
    assert _state(hass, "light", RELAY_ID).state == "on"


@pytest.mark.parametrize(
    ("failure", "state"),
    [
        ("connection", STATE_UNAVAILABLE),
        ("http_error", STATE_UNAVAILABLE),
        ("invalid_json", STATE_UNAVAILABLE),
        ("timeout", "off"),
        ("empty", "off"),
    ],
)
@pytest.mark.parametrize("full", [True, False])
async def test_failures(
    hass: HomeAssistant,
    box: FakeEedomusBox,
    coordinator,
    poll,
    failure: str,
    state: str,
    full: bool,
) -> None:
    """A fast poll that fails has the same effect as a full refresh."""
    box.fail(failure)
    # Nothing changes at first
    for expected in ("off", state):
        coordinator._full_refresh_needed = full
        await poll()
        assert _state(hass, "light", RELAY_ID).state == expected
        _outlast(coordinator, OUTAGE_GRACE)

    box.recover()
    await poll()
    assert _state(hass, "light", RELAY_ID).state == "off"


async def test_short_outage(
    hass: HomeAssistant, box: FakeEedomusBox, coordinator, poll
) -> None:
    """Failures that last less than 30 seconds change no state."""
    changes: list[str] = []

    @callback
    def changed(event: Event) -> None:
        # The timing sensors follow the full refreshes
        if not event.data["entity_id"].startswith("sensor.box_"):
            changes.append(event.data["entity_id"])

    hass.bus.async_listen(EVENT_STATE_CHANGED, changed)
    for full in (True, False, True):
        box.fail("connection")
        await poll()
        _outlast(coordinator, OUTAGE_GRACE - 1)
        await poll()
        # A success starts it all over
        box.recover()
        coordinator._full_refresh_needed = full
        await poll()
    assert changes == []

    box.fail("connection")
    await poll()
    _outlast(coordinator, OUTAGE_GRACE)
    await poll()
    assert _state(hass, "light", RELAY_ID).state == STATE_UNAVAILABLE


async def test_rejected_poll(
    hass: HomeAssistant, box: FakeEedomusBox, coordinator, poll
) -> None:
    """A single rejection is not enough to ask for new credentials."""
    box.fail("auth", "periph.caract")
    assert await poll() == FAST
    assert await poll() == FULL
    assert hass.config_entries.flow.async_progress() == []
    box.fail("auth")
    assert await poll() == FAST
    assert hass.config_entries.flow.async_progress() == []
    assert _state(hass, "light", RELAY_ID).state == "off"
    assert await poll() == FULL
    (flow,) = hass.config_entries.flow.async_progress()
    assert flow["context"]["source"] == "reauth"


@pytest.mark.parametrize(
    ("failure", "level"),
    [
        ("connection", logging.ERROR),
        ("http_error", logging.ERROR),
        ("invalid_json", logging.ERROR),
        ("timeout", logging.WARNING),
    ],
)
async def test_outage_in_the_log(
    box: FakeEedomusBox,
    coordinator,
    poll,
    caplog: pytest.LogCaptureFixture,
    failure: str,
    level: int,
) -> None:
    """The first failure and the end are logged; the commands always are."""

    def logged(name: str) -> list[int]:
        levels = [
            record.levelno
            for record in caplog.records
            if record.name == f"custom_components.eedomus.{name}"
            and record.levelno >= logging.INFO
        ]
        caplog.clear()
        return levels

    caplog.set_level(logging.DEBUG)
    for _ in range(2):
        logged("")
        box.fail(failure)
        await poll()
        first = [r.levelno for r in caplog.records if r.levelno >= logging.WARNING]
        # The traceback of the coordinator comes too, except for a timeout
        assert first == ([level] if failure == "timeout" else [level, logging.ERROR])
        for full in (True, False):
            caplog.clear()
            coordinator._full_refresh_needed = full
            await poll()
            assert not [r for r in caplog.records if r.levelno >= logging.WARNING]
        for _ in range(2):
            caplog.clear()
            await coordinator.async_set_periph_value(RELAY_ID, "100")
            assert level in logged("eedomus_client")
        box.recover()
        await poll()
        assert logged("eedomus_client") == [logging.INFO]
        await poll()
        assert logged("eedomus_client") == []


async def test_nothing_changed(
    hass: HomeAssistant,
    box: FakeEedomusBox,
    coordinator,
    poll,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Unchanged values neither write a state nor a line of log."""
    # An invalid level must not be logged at each poll
    box.update(BATTERY_ID, battery="unknown")
    await poll()
    await poll()
    changes: list[str] = []

    @callback
    def changed(event: Event) -> None:
        changes.append(event.data["entity_id"])

    hass.bus.async_listen(EVENT_STATE_CHANGED, changed)
    caplog.clear()
    with caplog.at_level(logging.INFO):
        for _ in range(3):
            await poll()
    assert changes == []
    assert [
        record.getMessage()
        for record in caplog.records
        if record.levelno >= logging.INFO and "eedomus" in record.name
    ] == []


async def test_timing_sensors_follow_the_full_refreshes(
    hass: HomeAssistant, box: FakeEedomusBox, coordinator, poll, full_refresh
) -> None:
    """They are written by a full refresh, and when the box goes and returns."""
    (entity_id,) = [
        state.entity_id
        for state in hass.states.async_all("sensor")
        if state.attributes.get("friendly_name") == "Box eedomus Eedomus API Time"
    ]
    await poll()
    before = hass.states.get(entity_id)
    await full_refresh()
    assert hass.states.get(entity_id).last_updated > before.last_updated
    box.fail("connection")
    await poll()
    _outlast(coordinator, OUTAGE_GRACE)
    await poll()
    assert hass.states.get(entity_id).state == STATE_UNAVAILABLE
    box.recover()
    await poll()
    assert hass.states.get(entity_id).state != STATE_UNAVAILABLE


async def test_outage_logged_once(
    box: FakeEedomusBox, poll, caplog: pytest.LogCaptureFixture
) -> None:
    """A box that stays down does not log a traceback at each poll."""
    box.fail("connection")
    for _ in range(3):
        await poll()
    assert (
        sum(
            1
            for record in caplog.records
            if record.levelno == logging.ERROR and record.exc_info
        )
        == 1
    )


class TestEverythingIgnored:
    """Every peripheral may be ignored."""

    @pytest.fixture
    def entry_options(self, box: FakeEedomusBox) -> dict[str, Any]:
        """Ignore every peripheral of the box."""
        return {"ignored_peripherals": list(box.peripherals)}

    @pytest.mark.parametrize("full", [True, False])
    @pytest.mark.parametrize("failure", [None, "timeout"])
    async def test_no_data(
        self,
        box: FakeEedomusBox,
        coordinator,
        poll,
        caplog: pytest.LogCaptureFixture,
        failure: str | None,
        full: bool,
    ) -> None:
        """There is no data, which is not worth a warning."""
        if failure:
            box.fail(failure)
        caplog.clear()
        for _ in range(2):
            coordinator._full_refresh_needed = full
            await poll()
            assert coordinator.data == {}
        if not failure:
            assert not [r for r in caplog.records if r.levelno >= logging.WARNING]


class TestClimate:
    """A thermostat follows the values of the box."""

    @pytest.fixture
    def box(self, box: FakeEedomusBox) -> FakeEedomusBox:
        """Add a setpoint and its temperature sensor."""
        box.add("1000020", "Heating", "15", last_value="19")
        box.add("1000021", "Room", "7", parent_periph_id="1000020", last_value="18.5")
        return box

    async def test_poll(self, hass: HomeAssistant, box: FakeEedomusBox, poll) -> None:
        """The setpoint and the temperature are read at each poll."""
        box.update("1000020", last_value="21")
        box.update("1000021", last_value="22")
        await poll()
        attributes = _state(hass, "climate", "1000020").attributes
        assert attributes["temperature"] == 21
        assert attributes["current_temperature"] == 22

    async def test_unexpected_value(
        self, box: FakeEedomusBox, poll, caplog: pytest.LogCaptureFixture
    ) -> None:
        """A value that is not a number is not an error."""
        box.update("1000021", last_value="1.2.3")
        await poll()
        assert "Unexpected error updating listener" not in caplog.text


class TestInterval:
    """The polling interval goes down to 5 seconds."""

    @pytest.fixture
    def entry_options(self) -> dict[str, Any]:
        """Return an interval that former releases accepted."""
        return {"scan_interval": 1}

    async def test_form(
        self, hass: HomeAssistant, init_integration: MockConfigEntry
    ) -> None:
        """The form refuses less; a lower stored value is not applied."""
        entry_data = hass.data[DOMAIN][init_integration.entry_id]
        assert entry_data[COORDINATOR].update_interval.total_seconds() == 5

        form = await hass.config_entries.options.async_init(init_integration.entry_id)
        result = await hass.config_entries.options.async_configure(
            form["flow_id"], {"scan_interval": 4}
        )
        assert result["type"] is FlowResultType.FORM
        assert result["errors"] == {"scan_interval": "invalid_scan_interval"}

        result = await hass.config_entries.options.async_configure(
            form["flow_id"], {"scan_interval": 5}
        )
        assert result["type"] is FlowResultType.CREATE_ENTRY
        await hass.async_block_till_done()
        assert init_integration.options["scan_interval"] == 5
