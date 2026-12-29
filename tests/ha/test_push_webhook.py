"""The webhook called by the box, in a real Home Assistant."""

from __future__ import annotations

import asyncio
import logging
import socket
from collections.abc import Awaitable, Callable, Generator
from http import HTTPStatus
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.components import webhook
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.network import NoURLAvailableError
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util import mock_real_ip
from pytest_homeassistant_custom_component.typing import ClientSessionGenerator

import custom_components.eedomus as eedomus
from custom_components.eedomus.const import COORDINATOR, DOMAIN
from custom_components.eedomus.coordinator import EedomusDataUpdateCoordinator
from custom_components.eedomus.eedomus_client import EedomusClient

from .fake_box import (
    BOX_HOST,
    DIMMER_ID,
    RELAY_ID,
    SELECT_ID,
    TEMPERATURE_ID,
    FakeEedomusBox,
)
from .flow_helpers import submit_rooms

OTHER_HOST = "192.0.2.20"
NEW_SECRET = "new-fake-secret"

Call = Callable[..., Awaitable[HTTPStatus]]


@pytest.fixture(autouse=True)
def local_addresses() -> Generator[None]:
    """Have the fictitious addresses considered local."""
    with patch(
        "homeassistant.components.webhook.network_util.is_local", return_value=True
    ):
        yield


@pytest.fixture
def coordinator(
    hass: HomeAssistant, init_integration: MockConfigEntry
) -> EedomusDataUpdateCoordinator:
    """Return the coordinator of the integration."""
    return hass.data[DOMAIN][init_integration.entry_id][COORDINATOR]


@pytest.fixture
async def call(
    hass: HomeAssistant,
    hass_client_no_auth: ClientSessionGenerator,
    init_integration: MockConfigEntry,
) -> Call:
    """Return a function calling the webhook, from the box by default."""
    set_ip = mock_real_ip(hass.http.app)
    client = await hass_client_no_auth()

    async def _call(
        params: dict[str, Any] | None = None,
        *,
        method: str = "GET",
        remote: str = BOX_HOST,
        **kwargs: Any,
    ) -> HTTPStatus:
        set_ip(remote)
        response = await client.request(
            method,
            webhook.async_generate_path(init_integration.data["webhook_id"]),
            params=params,
            **kwargs,
        )
        return HTTPStatus(response.status)

    return _call


@pytest.fixture
async def read(
    hass: HomeAssistant, box: FakeEedomusBox, coordinator
) -> Callable[[], Awaitable[list[str]]]:
    """Return a function waiting for the reads; it returns what they asked."""
    box.calls.clear()

    async def _read() -> list[str]:
        if coordinator._read_task:
            await coordinator._read_task
        await hass.async_block_till_done()
        return [params["periph_id"] for params in box.called("periph.caract")]

    return _read


class SlowBox:
    """Hold the answers of periph.caract, which the box has already given."""

    def __init__(self, coordinator: EedomusDataUpdateCoordinator) -> None:
        """Wrap the client of a coordinator."""
        self.asked = asyncio.Event()
        self.release = asyncio.Event()
        real = coordinator.client.get_periph_caract

        async def _get(*args: Any) -> dict[str, Any]:
            answer = await real(*args)
            self.asked.set()
            await self.release.wait()
            return answer

        coordinator.client.get_periph_caract = _get


def _is(hass: HomeAssistant, periph_id: str) -> str:
    """Return the state of a light."""
    return hass.states.get(f"light.eedomus_{periph_id}").state


async def test_value(
    hass: HomeAssistant, call: Call, read, coordinator: EedomusDataUpdateCoordinator
) -> None:
    """A value is applied at once, without any request to the box."""
    next_poll = coordinator._unsub_refresh
    assert await call({"periph_id": RELAY_ID, "value": "100"}) is HTTPStatus.OK
    assert _is(hass, RELAY_ID) == "on"
    assert await call({"periph_id": TEMPERATURE_ID, "value": "-3.5"}) is HTTPStatus.OK
    assert hass.states.get(f"sensor.eedomus_{TEMPERATURE_ID}").state == "-3.5"
    assert await call({"periph_id": SELECT_ID, "value": "2"}) is HTTPStatus.OK
    assert hass.states.get(f"select.eedomus_{SELECT_ID}").state == "Movie"

    periph = coordinator.data[SELECT_ID]
    assert (periph["last_value"], periph["last_value_text"]) == ("2", "Movie")
    assert periph["last_value_change"] > "2026-01-01 12:00:00"
    assert await read() == []
    # The next poll is not postponed
    assert coordinator._unsub_refresh is next_poll


async def test_same_value(
    call: Call, read, coordinator: EedomusDataUpdateCoordinator
) -> None:
    """The date of the latest change is kept, only the contact is noted."""
    before = dict(coordinator.data[RELAY_ID])
    assert await call({"periph_id": RELAY_ID, "value": "0"}) is HTTPStatus.OK
    after = dict(coordinator.data[RELAY_ID])
    assert after.pop("last_push")
    assert after == before
    assert await read() == []


@pytest.mark.parametrize(
    "kwargs",
    [
        {"json": {"periph_id": RELAY_ID, "value": 100}},
        {"json": {"periph_id": int(RELAY_ID), "value": "100"}},
        {"data": {"periph_id": RELAY_ID, "value": "100"}},
        {"params": {"periph_id": RELAY_ID}, "json": {"value": "100"}},
        {"params": {"periph_id": RELAY_ID, "value": "100"}},
    ],
)
async def test_post(hass: HomeAssistant, call: Call, read, kwargs) -> None:
    """The parameters may be in the body."""
    params = kwargs.pop("params", None)
    assert await call(params, method="POST", **kwargs) is HTTPStatus.OK
    assert _is(hass, RELAY_ID) == "on"
    assert await read() == []


@pytest.mark.parametrize(
    ("periph_id", "value"),
    [
        (RELAY_ID, None),
        (RELAY_ID, ""),
        # Not in the list of values
        (RELAY_ID, "1"),
        (RELAY_ID, "On"),
        # Not a number
        (TEMPERATURE_ID, "[VALUE]"),
        (TEMPERATURE_ID, "nan"),
        (TEMPERATURE_ID, "21,5"),
    ],
)
async def test_read(
    hass: HomeAssistant,
    box: FakeEedomusBox,
    call: Call,
    read,
    periph_id: str,
    value: str | None,
) -> None:
    """Without a value, or with a doubtful one, the box is asked."""
    box.update(RELAY_ID, last_value="100")
    box.update(TEMPERATURE_ID, last_value="22.5")
    params = {"periph_id": periph_id} | ({} if value is None else {"value": value})
    assert await call(params) is HTTPStatus.OK
    assert await read() == [periph_id]
    if periph_id == RELAY_ID:
        assert _is(hass, RELAY_ID) == "on"
    else:
        assert hass.states.get(f"sensor.eedomus_{periph_id}").state == "22.5"


async def test_burst(
    hass: HomeAssistant, box: FakeEedomusBox, call: Call, read, coordinator
) -> None:
    """The box gets its answer at once; its calls are merged."""
    slow = SlowBox(coordinator)
    await call({"periph_id": RELAY_ID})
    await slow.asked.wait()
    # The answer being received is already outdated
    box.update(RELAY_ID, last_value="100")
    box.update(DIMMER_ID, last_value="0")
    for _ in range(3):
        await call({"periph_id": RELAY_ID})
        await call({"periph_id": DIMMER_ID})
    slow.release.set()
    assert await read() == [RELAY_ID, f"{RELAY_ID},{DIMMER_ID}"]
    assert _is(hass, RELAY_ID) == "on"
    assert _is(hass, DIMMER_ID) == "off"


@pytest.mark.parametrize("full", [True, False])
async def test_poll_in_flight(
    hass: HomeAssistant, box: FakeEedomusBox, call: Call, coordinator, full: bool
) -> None:
    """An older value read by a poll does not replace a pushed one."""
    slow = SlowBox(coordinator)
    box.update(TEMPERATURE_ID, last_value="23.5")
    coordinator._full_refresh_needed = full
    poll = hass.async_create_task(coordinator.async_refresh())
    await slow.asked.wait()
    await call({"periph_id": SELECT_ID, "value": "2"})
    slow.release.set()
    await poll

    select = f"select.eedomus_{SELECT_ID}"
    assert hass.states.get(select).state == "Movie"
    assert coordinator.data[SELECT_ID]["last_value_text"] == "Movie"
    assert hass.states.get(f"sensor.eedomus_{TEMPERATURE_ID}").state == "23.5"

    # The next one is right
    await coordinator.async_refresh()
    assert hass.states.get(select).state == "Reading"


@pytest.mark.parametrize("request_", ["full", "poll", "read"])
async def test_request_not_sent_yet(
    hass: HomeAssistant, box: FakeEedomusBox, call: Call, read, coordinator, request_
) -> None:
    """A request that was waiting for its turn brings a newer value."""
    coordinator._full_refresh_needed = request_ == "full"
    async with EedomusClient._global_rate_limit_lock:
        if request_ == "read":
            await call({"periph_id": SELECT_ID})
            task = coordinator._read_task
        else:
            task = hass.async_create_task(coordinator.async_refresh())
        await asyncio.sleep(0)
        await call({"periph_id": SELECT_ID, "value": "2"})
        box.update(SELECT_ID, last_value="0")
    await task
    await hass.async_block_till_done()
    assert hass.states.get(f"select.eedomus_{SELECT_ID}").state == "None"


async def test_failed_read(
    hass: HomeAssistant, box: FakeEedomusBox, call: Call, read
) -> None:
    """A read that fails changes nothing; the next one works."""
    box.fail("connection")
    assert await call({"periph_id": RELAY_ID}) is HTTPStatus.OK
    await read()
    assert _is(hass, RELAY_ID) == "off"
    box.recover()
    box.update(RELAY_ID, last_value="100")
    await call({"periph_id": RELAY_ID})
    await read()
    assert _is(hass, RELAY_ID) == "on"


async def test_unknown(call: Call, read, coordinator) -> None:
    """An unknown peripheral is neither an error nor created."""
    known = set(coordinator.data)
    assert await call({"periph_id": "999"}) is HTTPStatus.OK
    assert await call({"periph_id": "999", "value": "1"}) is HTTPStatus.OK
    assert await read() == []
    assert set(coordinator.data) == known


class TestIgnored:
    """An ignored peripheral."""

    @pytest.fixture
    def entry_options(self) -> dict[str, Any]:
        """Ignore a peripheral."""
        return {"ignored_peripherals": [RELAY_ID]}

    async def test_nothing_done(
        self, call: Call, read, coordinator, caplog: pytest.LogCaptureFixture
    ) -> None:
        """The box cannot know: it is not an error."""
        assert await call({"periph_id": RELAY_ID}) is HTTPStatus.OK
        assert await call({"periph_id": RELAY_ID, "value": "100"}) is HTTPStatus.OK
        assert await read() == []
        assert RELAY_ID not in coordinator.data
        assert "unknown peripheral" not in caplog.text


class TestNotIncluded:
    """A peripheral outside of the selection, even one added later on the box."""

    @pytest.fixture
    def entry_options(self) -> dict[str, Any]:
        """Include another peripheral."""
        return {"included_peripherals": [DIMMER_ID]}

    @pytest.mark.parametrize("periph_id", [RELAY_ID, "999"])
    async def test_nothing_done(
        self,
        call: Call,
        read,
        coordinator,
        periph_id: str,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """Like an ignored one."""
        caplog.set_level(logging.DEBUG)
        assert await call({"periph_id": periph_id}) is HTTPStatus.OK
        assert await call({"periph_id": periph_id, "value": "1"}) is HTTPStatus.OK
        assert await read() == []
        assert set(coordinator.data) == {DIMMER_ID}
        assert "unknown peripheral" not in caplog.text


@pytest.mark.parametrize(
    "kwargs",
    [
        {},
        {"params": {"value": "1"}},
        {"params": {"periph_id": ""}},
        {"params": {"periph_id": "all"}},
        {"params": {"periph_id": f"{RELAY_ID},{DIMMER_ID}"}},
        {"params": {"periph_id": "١"}},
        {"params": {"periph_id": "1" * 13}},
        {"params": {"periph_id": RELAY_ID, "value": "9" * 256}},
        {"method": "POST", "json": [RELAY_ID]},
        {"method": "POST", "json": [["periph_id", RELAY_ID]]},
        {"method": "POST", "json": {"periph_id": [RELAY_ID]}},
        {"method": "POST", "json": {"periph_id": True}},
        {"method": "POST", "json": {"periph_id": RELAY_ID, "value": {"a": 1}}},
        {"method": "POST", "data": b"{"},
        {"method": "POST", "data": b"\xff"},
        {"method": "POST", "data": b"[" * 100000},
    ],
)
async def test_invalid(
    call: Call, read, caplog: pytest.LogCaptureFixture, kwargs: dict[str, Any]
) -> None:
    """Invalid calls are refused, without filling the log."""
    caplog.clear()
    assert await call(**kwargs) is HTTPStatus.BAD_REQUEST
    assert await read() == []
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]


async def test_unexpected_error(
    call: Call, coordinator, caplog: pytest.LogCaptureFixture
) -> None:
    """Home Assistant does not see the error: it would log the secret id."""
    with patch.object(coordinator, "async_push_value", side_effect=RuntimeError):
        status = await call({"periph_id": RELAY_ID, "value": "100"})
    assert status is HTTPStatus.INTERNAL_SERVER_ERROR
    assert "Failed to handle a webhook call" in caplog.text
    assert "Error processing webhook" not in caplog.text


async def test_local_only(hass: HomeAssistant, call: Call, coordinator) -> None:
    """Home Assistant drops the calls of the Internet."""
    with patch(
        "homeassistant.components.webhook.network_util.is_local", return_value=False
    ):
        await call({"periph_id": RELAY_ID, "value": "100"})
    assert _is(hass, RELAY_ID) == "off"


class TestBoxAddress:
    """Only the box may call the webhook."""

    async def test_other_address(
        self, hass: HomeAssistant, call: Call, read, caplog: pytest.LogCaptureFixture
    ) -> None:
        """Another address is refused, which is logged once."""
        for params in ({"periph_id": RELAY_ID}, {"periph_id": RELAY_ID, "value": "1"}):
            assert await call(params, remote=OTHER_HOST) is HTTPStatus.FORBIDDEN
        assert await read() == []
        assert caplog.text.count("is not the address of the box") == 1
        mapped = f"::ffff:{BOX_HOST}"
        params = {"periph_id": RELAY_ID, "value": "100"}
        assert await call(params, remote=mapped) is HTTPStatus.OK
        assert _is(hass, RELAY_ID) == "on"

    @pytest.fixture
    def entry_options(self, request: pytest.FixtureRequest) -> dict[str, Any]:
        """Return the options of the test."""
        return getattr(request, "param", {})

    @pytest.mark.parametrize(
        "entry_options", [{"webhook_box_only": False}], indirect=True
    )
    async def test_turned_off(self, hass: HomeAssistant, call: Call) -> None:
        """Any local address is accepted."""
        params = {"periph_id": RELAY_ID, "value": "100"}
        assert await call(params, remote=OTHER_HOST) is HTTPStatus.OK
        assert _is(hass, RELAY_ID) == "on"


class TestBoxName:
    """The address of the box may be a name."""

    @pytest.fixture
    def box(self, box: FakeEedomusBox) -> FakeEedomusBox:
        """Give a name to the box."""
        box.host = "box.example"
        return box

    @pytest.fixture
    def resolve(self, hass: HomeAssistant) -> Generator[AsyncMock]:
        """Stand in for the name server."""
        answer = [(socket.AF_INET, 0, 0, "", (BOX_HOST, 0))]
        with patch.object(
            hass.loop, "getaddrinfo", AsyncMock(return_value=answer)
        ) as mock:
            yield mock

    async def test_name(self, call: Call, coordinator, resolve: AsyncMock) -> None:
        """The name is resolved, though not at each call."""
        # Two at once: the second one waits for the name too
        answer = resolve.return_value

        async def slow(*args: Any) -> list[tuple]:
            await asyncio.sleep(0.05)
            return answer

        resolve.side_effect = slow
        params = {"periph_id": RELAY_ID}
        assert await asyncio.gather(call(params), call(params)) == [HTTPStatus.OK] * 2
        resolve.assert_awaited_once_with("box.example", None)
        for _ in range(3):
            assert await call(params, remote=OTHER_HOST) is HTTPStatus.FORBIDDEN
        assert resolve.await_count == 1

    async def test_new_address(
        self, call: Call, coordinator, resolve: AsyncMock
    ) -> None:
        """A box that changes of address is recognized within a minute."""
        params = {"periph_id": RELAY_ID}
        assert await call(params) is HTTPStatus.OK
        resolve.return_value = [(socket.AF_INET, 0, 0, "", (OTHER_HOST, 0))]
        with patch("custom_components.eedomus.http_access.RESOLVE_INTERVAL", 0):
            assert await call(params, remote=OTHER_HOST) is HTTPStatus.OK
        assert await call(params) is HTTPStatus.FORBIDDEN

    async def test_unknown_name(
        self, call: Call, coordinator, resolve: AsyncMock
    ) -> None:
        """A name that cannot be resolved lets nobody in."""
        resolve.side_effect = socket.gaierror
        assert await call({"periph_id": RELAY_ID}) is HTTPStatus.FORBIDDEN


class TestLifecycle:
    """The id of the webhook, and its registration."""

    @staticmethod
    def _registered(hass: HomeAssistant, webhook_id: str) -> bool:
        """Whether a webhook is registered."""
        return webhook_id in hass.data.get("webhook", {})

    async def test_existing_entry(
        self,
        hass: HomeAssistant,
        config_entry: MockConfigEntry,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """The id is generated at the setup, without a reload, and kept."""
        with patch.object(
            eedomus, "async_setup_entry", wraps=eedomus.async_setup_entry
        ) as setup:
            assert await hass.config_entries.async_setup(config_entry.entry_id)
            await hass.async_block_till_done()
        assert setup.await_count == 1
        webhook_id = config_entry.data["webhook_id"]
        assert self._registered(hass, webhook_id)

        assert await hass.config_entries.async_reload(config_entry.entry_id)
        await hass.async_block_till_done()
        assert config_entry.data["webhook_id"] == webhook_id
        assert self._registered(hass, webhook_id)

        assert await hass.config_entries.async_unload(config_entry.entry_id)
        assert not self._registered(hass, webhook_id)
        # An id in the log would no longer be a secret
        assert webhook_id not in "".join(
            record.getMessage()
            for record in caplog.records
            if record.name.startswith("custom_components")
        )

    @pytest.mark.parametrize("step", ["reconfigure", "reauth"])
    async def test_kept_by_a_reconfiguration(
        self,
        hass: HomeAssistant,
        box: FakeEedomusBox,
        init_integration: MockConfigEntry,
        step: str,
    ) -> None:
        """The box does not have to be configured again."""
        webhook_id = init_integration.data["webhook_id"]
        box.api_secret = NEW_SECRET
        if step == "reauth":
            form = await init_integration.start_reauth_flow(hass)
            user_input = {"api_user": box.api_user, "api_secret": NEW_SECRET}
        else:
            form = await init_integration.start_reconfigure_flow(hass)
            user_input = {
                "api_host": box.host,
                "api_user": box.api_user,
                "api_secret": NEW_SECRET,
                "api_eedomus": True,
                "enable_api_proxy": False,
            }
        with patch(
            "custom_components.eedomus.eedomus_client.DEFAULT_MIN_REQUEST_DELAY", 0.0
        ):
            result = await hass.config_entries.flow.async_configure(
                form["flow_id"], user_input
            )
            await hass.async_block_till_done()
            result = await submit_rooms(hass, result)
        assert result["type"] is FlowResultType.ABORT
        assert init_integration.data["api_secret"] == NEW_SECRET
        assert init_integration.data["webhook_id"] == webhook_id
        assert self._registered(hass, webhook_id)

    async def test_turned_off_and_on(
        self, hass: HomeAssistant, init_integration: MockConfigEntry
    ) -> None:
        """The option of the webhooks also applies to this one."""
        webhook_id = init_integration.data["webhook_id"]
        for enabled in (False, True):
            hass.config_entries.async_update_entry(
                init_integration, options={"enable_webhook": enabled}
            )
            await hass.async_block_till_done()
            assert self._registered(hass, webhook_id) is enabled

    async def test_push_only(
        self, hass: HomeAssistant, config_entry: MockConfigEntry
    ) -> None:
        """There is nothing to update without polling."""
        hass.config_entries.async_update_entry(
            config_entry,
            data={**config_entry.data, "api_eedomus": False, "enable_api_proxy": True},
        )
        assert await hass.config_entries.async_setup(config_entry.entry_id)
        assert "webhook_id" not in config_entry.data


class TestUrl:
    """The options form shows the URL."""

    @staticmethod
    async def _shown(hass: HomeAssistant, entry: MockConfigEntry) -> str:
        """Return the URL of the form."""
        form = await hass.config_entries.options.async_init(entry.entry_id)
        return form["description_placeholders"]["webhook_url"]

    async def test_url(
        self, hass: HomeAssistant, init_integration: MockConfigEntry
    ) -> None:
        """Neither the URL on the Internet nor the cloud: they would not work."""
        path = f"/api/webhook/{init_integration.data['webhook_id']}"
        await hass.config.async_update(
            internal_url="http://192.0.2.30:8123", external_url="https://ha.example"
        )
        url = await self._shown(hass, init_integration)
        assert url == f"http://192.0.2.30:8123{path}"

        with patch(
            "homeassistant.components.webhook.get_url", side_effect=NoURLAvailableError
        ):
            assert await self._shown(hass, init_integration) == path

        hass.config_entries.async_update_entry(
            init_integration, options={"enable_webhook": False}
        )
        await hass.async_block_till_done()
        assert await self._shown(hass, init_integration) == "-"
