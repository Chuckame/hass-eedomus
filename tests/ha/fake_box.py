"""A fictitious eedomus box answering the HTTP API in memory.

FakeEedomusBox stands in for the aiohttp session handed to EedomusClient, so
the whole client runs for real (encoding, JSON parsing, error handling, rate
limiting). Alter the box between two refreshes to simulate an incident:

    box.remove("1000001")                     # peripheral deleted on the box
    box.update("1000003", last_value="21.5")  # new value
    box.fail("timeout")                       # every call fails...
    box.fail("http_error", "periph.caract")   # ...or a single action
    box.fail("empty", "periph.list")          # success with an empty list
    box.recover()                             # back to normal

Failure kinds: "connection", "timeout", "http_error", "auth", "invalid_json",
"empty". Wrong credentials in the config entry get the "auth" answer too, so
changing box.api_secret simulates a revoked secret.

All data is invented: names, ids and the 192.0.2.x address (RFC 5737).
"""

from __future__ import annotations

import copy
import json
from typing import Any

import aiohttp
from yarl import URL

BOX_HOST = "192.0.2.10"
BOX_API_USER = "fake-user"
BOX_API_SECRET = "fake-secret"

# Peripheral ids of the default installation
RELAY_ID = "1000001"
DIMMER_ID = "1000002"
TEMPERATURE_ID = "1000003"
MULTI_PARENT_ID = "1000004"
MULTI_CHILD_1_ID = "1000005"
MULTI_CHILD_2_ID = "1000006"
BATTERY_ID = "1000007"
SELECT_ID = "1000008"

FAILURES = ("connection", "timeout", "http_error", "auth", "invalid_json", "empty")

# Ids of the rooms of the default installation
ROOM_IDS = {
    "Hallway": "11",
    "Living room": "12",
    "Office": "13",
    "Garage": "14",
    "Cellar": "15",
}

# Fields of the periph.list answer; every other one comes with periph.caract.
_LIST_FIELDS = (
    "periph_id",
    "parent_periph_id",
    "name",
    "value_type",
    "unit",
    "room_id",
    "room_name",
    "usage_id",
    "usage_name",
    "icon",
    "creation_date",
    "battery",
)
# Fields of periph.caract without show_config.
_CARACT_FIELDS = (
    "periph_id",
    "name",
    "last_value",
    "last_value_text",
    "unit",
    "battery",
    "last_value_change",
)


def _values(*pairs: tuple[str, str]) -> list[dict[str, str]]:
    """Build the value list of a list-type peripheral."""
    return [
        {"value": value, "description": description, "icon": ""}
        for value, description in pairs
    ]


def default_peripherals() -> list[dict[str, Any]]:
    """Return the peripherals of the default fictitious installation."""
    return [
        # On/off relay: same usage_id as a dimmer, only the value list and
        # the Z-Wave classes (37 = binary switch) tell them apart.
        {
            "periph_id": RELAY_ID,
            "name": "Hallway ceiling",
            "usage_id": "1",
            "usage_name": "Lampe",
            "room_name": "Hallway",
            "value_type": "list",
            "last_value": "0",
            "last_value_text": "Off",
            "values": _values(("0", "Off"), ("100", "On")),
            "NODE": "11",
            # A module missing from the Z-Wave table
            "MANUFACTURER_ID": "65535",
            "PRODUCT_TYPE_ID": "1",
            "PRODUCT_ID": "1",
            "BASIC": "4",
            # Generic type in hexadecimal, like the box: 0x10 = binary switch
            "GENERIC": "10",
            "SPECIFIC": "1",
            "SUPPORTED_CLASSES": "37,39,114,134",
        },
        # Real dimmer (38 = multilevel switch)
        {
            "periph_id": DIMMER_ID,
            "name": "Living room spots",
            "usage_id": "1",
            "usage_name": "Lampe",
            "room_name": "Living room",
            "value_type": "list",
            "last_value": "50",
            "last_value_text": "50%",
            "values": _values(
                ("0", "Off"),
                *((str(level), f"{level}%") for level in range(10, 100, 10)),
                ("100", "On"),
            ),
            "NODE": "12",
            "BASIC": "4",
            "GENERIC": "11",
            "SPECIFIC": "1",
            "SUPPORTED_CLASSES": "38,39,114,134",
        },
        {
            "periph_id": TEMPERATURE_ID,
            "name": "Office temperature",
            "usage_id": "7",
            "usage_name": "Température [ambiante]",
            "room_name": "Office",
            "value_type": "float",
            "unit": "°C",
            "last_value": "20.5",
        },
        # Two-channel relay: one parent and two children
        {
            "periph_id": MULTI_PARENT_ID,
            "name": "Double relay",
            "usage_id": "4",
            "usage_name": "Appareil électrique",
            "room_name": "Garage",
            "value_type": "list",
            "last_value": "0",
            "last_value_text": "Off",
            "values": _values(("0", "Off"), ("100", "On")),
            "NODE": "13",
            # Fibaro FGS-221
            "MANUFACTURER_ID": "271",
            "PRODUCT_TYPE_ID": "512",
            "PRODUCT_ID": "4106",
            "BASIC": "4",
            "GENERIC": "10",
            "SPECIFIC": "1",
            "CHANNEL_COUNT": "2",
            "SUPPORTED_CLASSES": "37,96,114,134",
        },
        {
            "periph_id": MULTI_CHILD_1_ID,
            "parent_periph_id": MULTI_PARENT_ID,
            "name": "Double relay channel 1",
            "usage_id": "2",
            "usage_name": "Autre",
            "room_name": "Garage",
            "value_type": "list",
            "last_value": "100",
            "last_value_text": "On",
            "values": _values(("0", "Off"), ("100", "On")),
            "NODE": "13",
            "MANUFACTURER_ID": "",
            "PRODUCT_TYPE_ID": "",
            "PRODUCT_ID": "",
        },
        {
            "periph_id": MULTI_CHILD_2_ID,
            "parent_periph_id": MULTI_PARENT_ID,
            "name": "Double relay channel 2",
            "usage_id": "2",
            "usage_name": "Autre",
            "room_name": "Garage",
            "value_type": "list",
            "last_value": "0",
            "last_value_text": "Off",
            "values": _values(("0", "Off"), ("100", "On")),
            "NODE": "13",
            "MANUFACTURER_ID": "",
            "PRODUCT_TYPE_ID": "",
            "PRODUCT_ID": "",
        },
        # Battery-powered motion detector
        {
            "periph_id": BATTERY_ID,
            "name": "Cellar motion",
            "usage_id": "37",
            "usage_name": "Mouvement",
            "room_name": "Cellar",
            "value_type": "list",
            "battery": "80",
            "last_value": "0",
            "last_value_text": "No motion",
            "values": _values(("0", "No motion"), ("100", "Motion")),
            "NODE": "14",
            "BASIC": "4",
            "GENERIC": "20",
        },
        # List-type peripheral mapped to a select
        {
            "periph_id": SELECT_ID,
            "name": "Evening scene",
            "usage_id": "43",
            "usage_name": "Scène",
            "room_name": "Living room",
            "value_type": "list",
            "last_value": "1",
            "last_value_text": "Reading",
            "values": _values(("0", "None"), ("1", "Reading"), ("2", "Movie")),
        },
    ]


class FakeEedomusBox:
    """In-memory eedomus box, usable as the session of EedomusClient."""

    def __init__(
        self,
        peripherals: list[dict[str, Any]] | None = None,
        *,
        host: str = BOX_HOST,
        api_user: str = BOX_API_USER,
        api_secret: str = BOX_API_SECRET,
    ) -> None:
        """Create a box, with the default installation unless told otherwise."""
        self.host = host
        self.api_user = api_user
        self.api_secret = api_secret
        # Every request received, as (action, query parameters)
        self.calls: list[tuple[str, dict[str, str]]] = []
        self.peripherals: dict[str, dict[str, Any]] = {}
        # Peripherals that periph.list leaves out
        self.unlisted: set[str] = set()
        self._failures: dict[str | None, str] = {}
        if peripherals is None:
            peripherals = default_peripherals()
        for peripheral in peripherals:
            self.add(**peripheral)

    # --- Altering the installation -------------------------------------------

    def add(self, periph_id: str, name: str, usage_id: str, **fields: Any) -> None:
        """Add a peripheral; any API field can be overridden."""
        peripheral = {
            "periph_id": periph_id,
            "parent_periph_id": "",
            "name": name,
            "usage_id": usage_id,
            "usage_name": "",
            "value_type": "float",
            "unit": "",
            "room_id": "1",
            "room_name": "",
            "icon": "",
            "battery": "",
            "creation_date": "2026-01-01 00:00:00",
            "last_value": "",
            "last_value_text": "",
            "last_value_change": "2026-01-01 12:00:00",
            "values": [],
        }
        # Each named room has its own id, like on the box
        if "room_id" not in fields and fields.get("room_name") in ROOM_IDS:
            peripheral["room_id"] = ROOM_IDS[fields["room_name"]]
        self.peripherals[periph_id] = peripheral | copy.deepcopy(fields)

    def update(self, periph_id: str, **fields: Any) -> None:
        """Change fields of a peripheral (last_value, name, usage_id...)."""
        self.peripherals[periph_id].update(copy.deepcopy(fields))

    def remove(self, *periph_ids: str) -> None:
        """Delete peripherals from the box."""
        for periph_id in periph_ids:
            del self.peripherals[periph_id]

    def clear(self) -> None:
        """Delete every peripheral."""
        self.peripherals.clear()

    # --- Failures ------------------------------------------------------------

    def fail(self, kind: str, action: str | None = None) -> None:
        """Make every call, or only those of one API action, fail."""
        if kind not in FAILURES:
            raise ValueError(f"unknown failure kind: {kind}")
        self._failures[action] = kind

    def recover(self, action: str | None = None) -> None:
        """Clear one failure, or all of them when no action is given."""
        if action is None:
            self._failures.clear()
        else:
            self._failures.pop(action, None)

    def called(self, action: str) -> list[dict[str, str]]:
        """Return the query parameters of every call to an API action."""
        return [params for name, params in self.calls if name == action]

    # --- aiohttp session interface -------------------------------------------

    def get(self, url: str, params: dict[str, Any] | None = None) -> _FakeRequest:
        """Stand in for aiohttp.ClientSession.get."""
        request = URL(url)
        assert request.host == self.host, f"unexpected request to {request.host}"
        # Like aiohttp: params are merged with the query of the URL
        query = dict(request.query) | {k: str(v) for k, v in (params or {}).items()}
        return _FakeRequest(self, request.path, query)

    def answer(self, path: str, query: dict[str, str]) -> tuple[int, bytes]:
        """Return the (status, body) answered to a request."""
        action = query.get("action", "")
        self.calls.append((action, query))

        failure = self._failures.get(action) or self._failures.get(None)
        if failure == "connection":
            raise aiohttp.ClientConnectionError("fake box unreachable")
        if failure == "timeout":
            raise TimeoutError
        if failure == "http_error":
            return 500, b"Internal Server Error"
        if failure == "invalid_json":
            return 200, b"<html>not JSON</html>"
        if failure == "auth" or (query.get("api_user"), query.get("api_secret")) != (
            self.api_user,
            self.api_secret,
        ):
            return self._json(
                success=0, body={"error_code": "1", "error_msg": "Bad credentials"}
            )
        if failure == "empty":
            return self._json(body=[])
        return self._dispatch(path, action, query)

    def _dispatch(
        self, path: str, action: str, query: dict[str, str]
    ) -> tuple[int, bytes]:
        """Answer a valid request."""
        periph_id = query.get("periph_id", "")
        if path == "/api/set" and action == "periph.value":
            self.update(periph_id, last_value=query["value"])
            return self._json(body={"result": "OK"})
        if action == "auth.test":
            return self._json(body={"auth": 1})
        if action == "periph.list":
            return self._json(
                body=[
                    {key: peripheral[key] for key in _LIST_FIELDS}
                    for periph_id, peripheral in self.peripherals.items()
                    if periph_id not in self.unlisted
                ]
            )
        if action == "periph.value_list":
            return self._json(
                body=[
                    {"periph_id": p["periph_id"], "values": p["values"]}
                    for p in self._select(periph_id)
                ]
            )
        if action == "periph.caract":
            body: Any = [
                self._caract(p, query.get("show_config") == "1")
                for p in self._select(periph_id)
            ]
            # Like the real box: a single id is answered with an object
            if periph_id != "all" and "," not in periph_id and body:
                body = body[0]
            return self._json(body=body)
        raise AssertionError(f"request not handled by the fake box: {path} {action}")

    def _select(self, periph_id: str) -> list[dict[str, Any]]:
        """Return the peripherals of a periph_id parameter ("all", "1,2"...)."""
        if periph_id == "all":
            return list(self.peripherals.values())
        wanted = periph_id.split(",")
        return [p for key, p in self.peripherals.items() if key in wanted]

    @staticmethod
    def _caract(peripheral: dict[str, Any], show_config: bool) -> dict[str, Any]:
        """Return the periph.caract answer of one peripheral."""
        if not show_config:
            return {key: peripheral[key] for key in _CARACT_FIELDS}
        hidden = (set(_LIST_FIELDS) - set(_CARACT_FIELDS)) | {"values"}
        return {key: value for key, value in peripheral.items() if key not in hidden}

    @staticmethod
    def _json(*, body: Any, success: int = 1) -> tuple[int, bytes]:
        """Serialize an API answer."""
        payload = {"success": success, "body": body}
        return 200, json.dumps(payload).encode("utf-8")


class _FakeRequest:
    """Minimal async context manager returned by FakeEedomusBox.get."""

    def __init__(self, box: FakeEedomusBox, path: str, query: dict[str, str]) -> None:
        """Keep the request until it is awaited."""
        self._box = box
        self._path = path
        self._query = query
        self.status = 0
        self._content = b""

    async def __aenter__(self) -> _FakeRequest:
        """Send the request."""
        self.status, self._content = self._box.answer(self._path, self._query)
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        """Nothing to release."""

    async def read(self) -> bytes:
        """Return the raw body."""
        return self._content
