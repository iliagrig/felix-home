"""Tuya's cloud, through Smart Life's sharing API. Its SDK blocks, so each call runs in a
thread."""

import asyncio
import json
import logging
from collections.abc import Callable
from typing import Any, Final

from tuya_sharing import CustomerDevice, Manager, SharingTokenListener

from felix_device_tuya.linked import LinkedDevice, Point, Session
from felix_sdk import DeviceKind

log = logging.getLogger(__name__)

CLIENT_ID: Final = "HA_3y9q4ak7g4ephrvke"
"""Home Assistant's, until Felix has its own: see whose registration links in
docs/architecture/devices.md."""
SCHEMA: Final = "haauthorize"
KINDS: Final = {
    **dict.fromkeys(["dj", "dd", "xdd", "fwd", "dc"], DeviceKind.LIGHT),
    **dict.fromkeys(["cz", "pc"], DeviceKind.PLUG),
    "kg": DeviceKind.SWITCH,
}
"""By Tuya's category."""
DETAIL: Final = "/v1.0/m/life/ha/devices/detail"
"""A device's details, its status among them, as the sharing SDK asks for them."""
SWITCHES: Final = ("switch_led", "switch_1", "switch")
"""On/off data points, the first a device has."""
LIGHT: Final = {
    "mode": ("work_mode",),
    "brightness": ("bright_value_v2", "bright_value"),
    "white": ("temp_value_v2", "temp_value"),
    "colour": ("colour_data_v2", "colour_data"),
}
"""A light's other data points, the first of each it has: bulbs have `_v2`, strips not."""


class CloudError(Exception):
    pass


class Cloud:
    """One call at a time: the SDK refreshes its token without a lock."""

    def __init__(self, session: Session, on_token: Callable[[dict[str, Any]], None]) -> None:
        listener = _TokenListener(on_token)
        self._manager = Manager(
            CLIENT_ID,
            session.user_code,
            session.terminal_id,
            session.endpoint,
            session.token,
            listener,
        )
        self._lock = asyncio.Lock()

    async def devices(self) -> tuple[list[LinkedDevice], list[tuple[str, str]]]:
        """Every device on the account, and the others' names with why they are left out."""
        async with self._lock:
            return await asyncio.to_thread(self._devices)

    async def send(self, device: str, values: dict[str, object]) -> None:
        """By code, all at once."""
        async with self._lock:
            await asyncio.to_thread(self._send, device, values)

    async def status(self, device: str) -> dict[str, object]:
        """Its data points by code, as it last reported them to the cloud."""
        async with self._lock:
            return await asyncio.to_thread(self._status, device)

    def _devices(self) -> tuple[list[LinkedDevice], list[tuple[str, str]]]:
        try:
            self._manager.update_device_cache()
            found: dict[str, CustomerDevice] = self._manager.device_map
            rooms = {id_: self._manager.query_room_by_device(id_) for id_ in found}
        except Exception as error:  # the SDK raises whatever its parsing hits
            raise CloudError(_why(error)) from error
        linked, left_out = [], []
        for id_, raw in found.items():
            room = rooms[id_].name if rooms[id_] else None
            match from_cloud(raw, room):
                case LinkedDevice() as device:
                    linked.append(device)
                case why:
                    log.info("%s (%s) left out: %s", raw.name, id_, why)
                    left_out.append((raw.name, why))
        return linked, left_out

    def _send(self, device: str, values: dict[str, object]) -> None:
        path = f"/v1.1/m/thing/{device}/commands"
        commands = [{"code": code, "value": value} for code, value in values.items()]
        try:
            # Not the SDK's send_commands: it drops a repeat within 10 s, and returns nothing.
            response = self._manager.customer_api.post(path, None, {"commands": commands})
        except Exception as error:  # the SDK raises whatever its parsing hits
            raise CloudError(_why(error)) from error
        if not response or response.get("result") is False:
            raise CloudError(f"refused the command: {response}")

    def _status(self, device: str) -> dict[str, object]:
        try:
            response = self._manager.customer_api.get(DETAIL, {"devIds": device})
        except Exception as error:  # the SDK raises whatever its parsing hits
            raise CloudError(_why(error)) from error
        if not response or not response.get("success"):
            raise CloudError(f"refused the request: {response}")
        try:
            [found] = response["result"]
            online = found.get("online", True)
            status = {str(item["code"]): item["value"] for item in found["status"]}
        except (AttributeError, KeyError, TypeError, ValueError) as error:
            raise CloudError(f"a status not as expected: {_why(error)}") from error
        if not online:
            raise CloudError("offline")
        return status


def from_cloud(device: CustomerDevice, room: str | None) -> LinkedDevice | str:
    """The device, or why Felix can't switch it."""
    if (kind := KINDS.get(device.category)) is None:
        return f"category {device.category!r} isn't a light, plug or switch"
    commands = set(device.function or ()) or set(device.status or ())
    if (switch := next((code for code in SWITCHES if code in commands), None)) is None:
        return "no on/off data point"
    local = {
        str(strategy.get("status_code")): int(dp)
        for dp, strategy in (device.local_strategy or {}).items()
        if device.support_local and not device.sub
    }
    points = (
        {role: _point(device, codes, local) for role, codes in LIGHT.items()}
        if kind is DeviceKind.LIGHT
        else {}
    )
    return LinkedDevice(
        id=device.id,
        name=device.name,
        room=room,
        kind=kind,
        local_key=device.local_key or "",
        switch=switch,
        dp=local.get(switch),
        **points,
    )


def _point(device: CustomerDevice, codes: tuple[str, ...], local: dict[str, int]) -> Point | None:
    """The first of `codes` the device takes, with its range; None if it takes none, or lists
    a range Felix can't read."""
    functions = device.function or {}
    if (code := next((code for code in codes if code in functions), None)) is None:
        return None
    try:
        spec = json.loads(functions[code].values or "{}")
        scale = spec.get("s", spec)  # a colour: its saturation and value
        low, high = int(scale.get("min", 0)), int(scale.get("max", 0))
    except (AttributeError, TypeError, ValueError) as error:
        log.info("%s: %s left out: its range %s", device.name, code, _why(error))
        return None
    return Point(code=code, dp=local.get(code), low=low, high=high)


class _TokenListener(SharingTokenListener):  # type: ignore[misc] # the SDK has no types
    def __init__(self, on_token: Callable[[dict[str, Any]], None]) -> None:
        self._on_token = on_token

    def update_token(self, token_info: dict[str, Any]) -> None:
        try:
            self._on_token(token_info)
        except Exception:
            log.exception(
                "can't keep the refreshed token: if the cloud refuses after a restart, "
                "run felix setup tuya again"
            )


def _why(error: Exception) -> str:
    return f"{type(error).__name__}: {error}" if str(error) else type(error).__name__
