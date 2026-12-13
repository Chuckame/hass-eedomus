"""Reconfiguration and re-authentication in a real Home Assistant."""

from __future__ import annotations

import asyncio
from collections.abc import Generator
from typing import Any
from unittest.mock import patch

import pytest
from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant, State
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

import custom_components.eedomus as eedomus
from custom_components.eedomus.const import COORDINATOR, DOMAIN

from .fake_box import RELAY_ID, ROOM_IDS, TEMPERATURE_ID, FakeEedomusBox
from .flow_helpers import submit_rooms

NEW_HOST = "192.0.2.20"
NEW_SECRET = "new-fake-secret"


@pytest.fixture(autouse=True)
def no_rate_limit() -> Generator[None]:
    """Do not wait between the requests of the connection test."""
    with patch(
        "custom_components.eedomus.eedomus_client.DEFAULT_MIN_REQUEST_DELAY", 0.0
    ):
        yield


@pytest.fixture
def setups() -> Generator[list[str]]:
    """Record the config entry of every setup."""
    calls: list[str] = []
    real = eedomus.async_setup_entry

    async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> bool:
        calls.append(entry.entry_id)
        return await real(hass, entry)

    with patch.object(eedomus, "async_setup_entry", _setup):
        yield calls


def _entities(hass: HomeAssistant, entry: MockConfigEntry) -> dict[str, tuple]:
    """Return the identity of every entity of an entry, by entity_id."""
    return {
        entity.entity_id: (entity.id, entity.unique_id, entity.created_at)
        for entity in er.async_entries_for_config_entry(
            er.async_get(hass), entry.entry_id
        )
    }


def _state(
    hass: HomeAssistant, entry: MockConfigEntry, domain: str, periph_id: str
) -> State:
    """Return the state of the entity of a peripheral."""
    entity_id = er.async_get(hass).async_get_entity_id(
        domain, DOMAIN, f"{entry.entry_id}_{periph_id}"
    )
    return hass.states.get(entity_id)


def _reauth_flows(hass: HomeAssistant) -> list[dict[str, Any]]:
    """Return the re-authentications in progress."""
    return [
        flow
        for flow in hass.config_entries.flow.async_progress_by_handler(DOMAIN)
        if flow["context"]["source"] == SOURCE_REAUTH
    ]


def _backfill_workers() -> list[asyncio.Task]:
    """Return the running history workers."""
    return [
        task
        for task in asyncio.all_tasks()
        if "eedomus_backfill_worker" in task.get_name()
    ]


async def _reconfigure(
    hass: HomeAssistant, entry: MockConfigEntry, **user_input: Any
) -> dict[str, Any]:
    """Open the reconfigure form and submit it, then the rooms step."""
    form = await entry.start_reconfigure_flow(hass)
    assert form["type"] is FlowResultType.FORM
    assert form["step_id"] == "reconfigure"
    result = await hass.config_entries.flow.async_configure(
        form["flow_id"],
        {
            "api_host": entry.data["api_host"],
            "api_user": entry.data["api_user"],
            "api_eedomus": True,
            "enable_api_proxy": False,
        }
        | user_input,
    )
    await hass.async_block_till_done()
    return await submit_rooms(hass, result)


def _assert_aborted(result: dict[str, Any], reason: str) -> None:
    """Check that the flow has ended successfully."""
    assert result["type"] is FlowResultType.ABORT, result.get("errors")
    assert result["reason"] == reason


class TestReconfigure:
    """Changing the connection settings of an existing entry."""

    async def test_new_host_and_secret(
        self,
        hass: HomeAssistant,
        box: FakeEedomusBox,
        init_integration: MockConfigEntry,
        setups: list[str],
    ) -> None:
        """Everything moves to the new settings; nothing is lost."""
        entities = _entities(hass, init_integration)
        unique_id = init_integration.unique_id
        box.host = NEW_HOST
        box.api_secret = NEW_SECRET
        box.update(TEMPERATURE_ID, last_value="18.2")

        result = await _reconfigure(
            hass, init_integration, api_host=NEW_HOST, api_secret=NEW_SECRET
        )

        _assert_aborted(result, "reconfigure_successful")
        assert setups == [init_integration.entry_id]
        assert init_integration.state is ConfigEntryState.LOADED
        assert init_integration.unique_id == unique_id
        assert init_integration.data["api_host"] == NEW_HOST
        assert init_integration.data["api_secret"] == NEW_SECRET
        assert entities and _entities(hass, init_integration) == entities
        assert _state(hass, init_integration, "sensor", TEMPERATURE_ID).state == "18.2"

    async def test_unchanged_settings_reload_once(
        self, hass: HomeAssistant, init_integration: MockConfigEntry, setups: list[str]
    ) -> None:
        """Submitting the same values still reloads, once."""
        # The first time adds history_api_host to the data
        _assert_aborted(
            await _reconfigure(hass, init_integration), "reconfigure_successful"
        )
        data = dict(init_integration.data)
        setups.clear()

        _assert_aborted(
            await _reconfigure(hass, init_integration), "reconfigure_successful"
        )

        assert init_integration.data == data
        assert setups == [init_integration.entry_id]

    @pytest.mark.parametrize("secret", [{}, {"api_secret": ""}])
    async def test_empty_secret_keeps_the_current_one(
        self,
        hass: HomeAssistant,
        box: FakeEedomusBox,
        init_integration: MockConfigEntry,
        secret: dict[str, str],
    ) -> None:
        """The secret is only replaced when a new one is typed."""
        box.host = NEW_HOST
        result = await _reconfigure(hass, init_integration, api_host=NEW_HOST, **secret)

        _assert_aborted(result, "reconfigure_successful")
        assert init_integration.data["api_secret"] == box.api_secret
        assert init_integration.state is ConfigEntryState.LOADED

    async def test_form_does_not_reveal_the_secret(
        self,
        hass: HomeAssistant,
        box: FakeEedomusBox,
        init_integration: MockConfigEntry,
    ) -> None:
        """The current values are suggested, except the secret."""
        form = await init_integration.start_reconfigure_flow(hass)

        suggested = {
            key.schema: (key.description or {}).get("suggested_value")
            for key in form["data_schema"].schema
        }
        assert suggested == {
            "api_host": box.host,
            "history_api_host": "",
            "api_user": box.api_user,
            "api_secret": None,
            "api_eedomus": True,
            "enable_api_proxy": False,
        }

    @pytest.mark.parametrize(
        ("failure", "error"),
        [
            ("auth", "invalid_auth"),
            ("connection", "cannot_connect"),
            ("timeout", "cannot_connect"),
            ("http_error", "cannot_connect"),
            ("invalid_json", "cannot_connect"),
        ],
    )
    @pytest.mark.parametrize("action", ["auth.test", "periph.list"])
    async def test_failed_check_changes_nothing(
        self,
        hass: HomeAssistant,
        box: FakeEedomusBox,
        init_integration: MockConfigEntry,
        setups: list[str],
        failure: str,
        error: str,
        action: str,
    ) -> None:
        """Refused settings leave the entry alone; the form can be retried."""
        data = dict(init_integration.data)
        box.host = NEW_HOST
        box.fail(failure, action)
        result = await _reconfigure(hass, init_integration, api_host=NEW_HOST)

        assert result["type"] is FlowResultType.FORM
        assert result["errors"] == {"base": error}
        assert init_integration.data == data
        assert setups == []

        box.recover()
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                "api_host": NEW_HOST,
                "api_user": box.api_user,
                "api_eedomus": True,
                "enable_api_proxy": False,
            },
        )
        await hass.async_block_till_done()
        result = await submit_rooms(hass, result)
        _assert_aborted(result, "reconfigure_successful")
        assert setups == [init_integration.entry_id]

    @pytest.mark.parametrize(
        ("user_input", "errors"),
        [
            ({"api_host": " "}, {"api_host": "empty_api_host"}),
            ({"api_user": ""}, {"api_user": "missing_api_user"}),
            ({"api_eedomus": False}, {"base": "no_mode_enabled"}),
        ],
    )
    async def test_invalid_input(
        self,
        hass: HomeAssistant,
        init_integration: MockConfigEntry,
        user_input: dict[str, Any],
        errors: dict[str, str],
    ) -> None:
        """Inconsistent settings are refused on the right field."""
        result = await _reconfigure(hass, init_integration, **user_input)
        assert result["type"] is FlowResultType.FORM
        assert result["errors"] == errors

    async def test_different_box_is_refused(
        self,
        hass: HomeAssistant,
        box: FakeEedomusBox,
        init_integration: MockConfigEntry,
    ) -> None:
        """A box with none of the known peripherals is another box."""
        box.host = NEW_HOST
        box.clear()
        box.add("2000001", "Other lamp", "1")
        result = await _reconfigure(hass, init_integration, api_host=NEW_HOST)

        assert result["type"] is FlowResultType.FORM
        assert result["errors"] == {"base": "different_box"}

    async def test_different_box_is_refused_when_not_loaded(
        self,
        hass: HomeAssistant,
        box: FakeEedomusBox,
        init_integration: MockConfigEntry,
    ) -> None:
        """Without any data from the box, its entities tell its peripherals."""
        box.host = NEW_HOST
        await hass.config_entries.async_reload(init_integration.entry_id)
        assert init_integration.state is ConfigEntryState.SETUP_RETRY

        box.clear()
        box.add("2000001", "Other lamp", "1")
        result = await _reconfigure(hass, init_integration, api_host=NEW_HOST)
        assert result["errors"] == {"base": "different_box"}

    async def test_same_box_with_other_peripherals(
        self,
        hass: HomeAssistant,
        box: FakeEedomusBox,
        init_integration: MockConfigEntry,
    ) -> None:
        """A single known peripheral is enough to recognize the box."""
        box.host = NEW_HOST
        box.clear()
        box.add("2000001", "New lamp", "1")
        box.add(RELAY_ID, "Hallway ceiling", "1")
        result = await _reconfigure(hass, init_integration, api_host=NEW_HOST)
        _assert_aborted(result, "reconfigure_successful")

    async def test_never_loaded_entry(
        self,
        hass: HomeAssistant,
        box: FakeEedomusBox,
        config_entry: MockConfigEntry,
        setups: list[str],
    ) -> None:
        """An entry stuck in retry, without any known peripheral, recovers."""
        box.host = NEW_HOST
        await hass.config_entries.async_setup(config_entry.entry_id)
        await hass.async_block_till_done()
        assert config_entry.state is ConfigEntryState.SETUP_RETRY
        setups.clear()

        result = await _reconfigure(hass, config_entry, api_host=NEW_HOST)

        _assert_aborted(result, "reconfigure_successful")
        assert setups == [config_entry.entry_id]
        assert config_entry.state is ConfigEntryState.LOADED
        await hass.config_entries.async_unload(config_entry.entry_id)

    @pytest.mark.parametrize(
        "entry_options",
        [
            {
                "api_host": "192.0.2.10",
                "api_user": "fake-user",
                "api_secret": "fake-secret",
                "history_api_host": "192.0.2.10",
                "api_eedomus": True,
                "enable_api_proxy": False,
                "scan_interval": 60,
            }
        ],
    )
    async def test_stale_options_do_not_revert(
        self,
        hass: HomeAssistant,
        box: FakeEedomusBox,
        init_integration: MockConfigEntry,
    ) -> None:
        """Connection settings left in the options do not win over the new ones."""
        box.host = NEW_HOST
        box.api_secret = NEW_SECRET
        result = await _reconfigure(
            hass,
            init_integration,
            api_host=NEW_HOST,
            api_secret=NEW_SECRET,
            enable_api_proxy=True,
        )
        _assert_aborted(result, "reconfigure_successful")

        await hass.config_entries.async_reload(init_integration.entry_id)
        await hass.async_block_till_done()

        assert init_integration.state is ConfigEntryState.LOADED
        options = dict(init_integration.options)
        # The rooms step stores the areas of the rooms, as the form suggested
        assert set(options.pop("room_areas")) == set(ROOM_IDS.values())
        assert options == {"scan_interval": 60}
        assert init_integration.data["api_host"] == NEW_HOST
        assert init_integration.data["api_secret"] == NEW_SECRET
        assert init_integration.data["history_api_host"] == ""
        assert init_integration.data["enable_api_proxy"] is True

    async def test_push_only_round_trip(
        self,
        hass: HomeAssistant,
        init_integration: MockConfigEntry,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """Pull, push only, then pull again: the same entities come back."""
        entities = _entities(hass, init_integration)

        result = await _reconfigure(
            hass, init_integration, api_eedomus=False, enable_api_proxy=True
        )
        _assert_aborted(result, "reconfigure_successful")
        assert init_integration.state is ConfigEntryState.LOADED
        assert COORDINATOR not in hass.data[DOMAIN][init_integration.entry_id]
        assert "Error while setting up" not in caplog.text
        assert _entities(hass, init_integration) == entities
        state = _state(hass, init_integration, "light", RELAY_ID)
        assert state.state == STATE_UNAVAILABLE

        # Push-only mode unloads too
        await hass.config_entries.async_reload(init_integration.entry_id)
        await hass.async_block_till_done()
        assert init_integration.state is ConfigEntryState.LOADED

        result = await _reconfigure(hass, init_integration)
        _assert_aborted(result, "reconfigure_successful")
        assert init_integration.state is ConfigEntryState.LOADED
        assert _entities(hass, init_integration) == entities
        assert _state(hass, init_integration, "light", RELAY_ID).state == "off"


class TestReauth:
    """The box rejects the credentials."""

    async def _solve(self, hass: HomeAssistant, box: FakeEedomusBox) -> dict[str, Any]:
        """Enter the credentials of the box in the re-authentication form."""
        (flow,) = _reauth_flows(hass)
        assert flow["step_id"] == "reauth_confirm"
        result = await hass.config_entries.flow.async_configure(
            flow["flow_id"], {"api_user": box.api_user, "api_secret": box.api_secret}
        )
        await hass.async_block_till_done()
        return result

    async def test_at_setup(
        self,
        hass: HomeAssistant,
        box: FakeEedomusBox,
        config_entry: MockConfigEntry,
        setups: list[str],
    ) -> None:
        """Rejected at setup: the entry asks for credentials, then loads."""
        box.api_secret = NEW_SECRET
        await hass.config_entries.async_setup(config_entry.entry_id)
        await hass.async_block_till_done()
        assert config_entry.state is ConfigEntryState.SETUP_ERROR
        assert _backfill_workers() == []
        setups.clear()

        _assert_aborted(await self._solve(hass, box), "reauth_successful")

        assert setups == [config_entry.entry_id]
        assert config_entry.state is ConfigEntryState.LOADED
        assert config_entry.data["api_secret"] == NEW_SECRET
        assert _reauth_flows(hass) == []
        await hass.config_entries.async_unload(config_entry.entry_id)

    @pytest.mark.parametrize("full", [True, False])
    async def test_during_refresh(
        self,
        hass: HomeAssistant,
        box: FakeEedomusBox,
        init_integration: MockConfigEntry,
        setups: list[str],
        full: bool,
    ) -> None:
        """Rejected by a full or partial refresh, with no entity lost."""
        entities = _entities(hass, init_integration)
        coordinator = hass.data[DOMAIN][init_integration.entry_id][COORDINATOR]
        box.fail("auth")
        coordinator._full_refresh_needed = full
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        if not full:
            # Confirmed by the next one, which is a full refresh
            assert _reauth_flows(hass) == []
            await coordinator.async_refresh()
            await hass.async_block_till_done()
        assert coordinator.last_update_success is False

        box.recover()
        box.api_secret = NEW_SECRET
        _assert_aborted(await self._solve(hass, box), "reauth_successful")

        assert setups == [init_integration.entry_id]
        assert init_integration.state is ConfigEntryState.LOADED
        assert _entities(hass, init_integration) == entities
        assert _state(hass, init_integration, "light", RELAY_ID).state == "off"

    async def test_same_credentials(
        self,
        hass: HomeAssistant,
        box: FakeEedomusBox,
        init_integration: MockConfigEntry,
        setups: list[str],
    ) -> None:
        """The box accepts the same credentials again: the entry is reloaded.

        Home Assistant no longer polls after a rejection, so without a reload
        the entities would stay unavailable.
        """
        coordinator = hass.data[DOMAIN][init_integration.entry_id][COORDINATOR]
        box.fail("auth")
        coordinator._full_refresh_needed = True
        await coordinator.async_refresh()
        await hass.async_block_till_done()

        box.recover()
        _assert_aborted(await self._solve(hass, box), "reauth_successful")

        assert setups == [init_integration.entry_id]
        assert _state(hass, init_integration, "light", RELAY_ID).state == "off"

    async def test_wrong_credentials_and_other_box(
        self,
        hass: HomeAssistant,
        box: FakeEedomusBox,
        init_integration: MockConfigEntry,
    ) -> None:
        """The form only accepts the credentials of the same box."""
        init_integration.async_start_reauth(hass)
        await hass.async_block_till_done()
        (flow,) = _reauth_flows(hass)

        result = await hass.config_entries.flow.async_configure(
            flow["flow_id"], {"api_user": box.api_user, "api_secret": "wrong"}
        )
        assert result["errors"] == {"base": "invalid_auth"}

        box.clear()
        box.add("2000001", "Other lamp", "1")
        result = await self._solve(hass, box)
        assert result["errors"] == {"base": "different_box"}

    @pytest.mark.parametrize("failure", ["timeout", "connection", "http_error"])
    async def test_other_failures_do_not_ask_for_credentials(
        self,
        hass: HomeAssistant,
        box: FakeEedomusBox,
        config_entry: MockConfigEntry,
        failure: str,
    ) -> None:
        """An unreachable box is retried, at setup as well as afterwards."""
        box.fail(failure)
        await hass.config_entries.async_setup(config_entry.entry_id)
        await hass.async_block_till_done()
        assert config_entry.state is ConfigEntryState.SETUP_RETRY
        assert _reauth_flows(hass) == []
        assert _backfill_workers() == []

        box.recover()
        await hass.config_entries.async_reload(config_entry.entry_id)
        await hass.async_block_till_done()
        assert config_entry.state is ConfigEntryState.LOADED
        assert len(_backfill_workers()) == 1

        box.fail(failure)
        coordinator = hass.data[DOMAIN][config_entry.entry_id][COORDINATOR]
        for full in (True, False):
            coordinator._full_refresh_needed = full
            await coordinator.async_refresh()
            await hass.async_block_till_done()
        assert _reauth_flows(hass) == []
        await hass.config_entries.async_unload(config_entry.entry_id)

    async def test_rejected_single_call_does_not_ask_for_credentials(
        self,
        hass: HomeAssistant,
        box: FakeEedomusBox,
        init_integration: MockConfigEntry,
        full_refresh,
    ) -> None:
        """Credentials accepted by another call are good."""
        box.fail("auth", "periph.value_list")
        await full_refresh()
        assert _reauth_flows(hass) == []

    @pytest.mark.parametrize(
        "entry_options", [{"history": True, "history_api_host": "192.0.2.10"}]
    )
    async def test_history_does_not_ask_for_credentials(
        self,
        hass: HomeAssistant,
        box: FakeEedomusBox,
        init_integration: MockConfigEntry,
    ) -> None:
        """The history endpoint (eedomus cloud) never triggers it."""
        coordinator = hass.data[DOMAIN][init_integration.entry_id][COORDINATOR]
        box.fail("auth", "periph.history")
        await coordinator.async_fetch_history_chunk(TEMPERATURE_ID)
        await hass.async_block_till_done()

        assert box.called("periph.history")
        assert _reauth_flows(hass) == []
