"""Tuya devices on the home network: found by their broadcasts, set and read over a connection
per command. tinytuya blocks, so a command runs in a thread."""

import asyncio
import json
import logging
import socket
import time
from collections.abc import Callable
from typing import Any, Final, NamedTuple

import tinytuya

from felix_device_tuya.linked import LinkedDevice

log = logging.getLogger(__name__)

PORTS: Final = (6666, 6667, 7000)
"""Protocol 3.1 broadcasts; 3.3 and later; answers to an app's discovery request."""
APP_PORT: Final = 7000
TIMEOUT: Final = 1.0
"""Seconds for each step of a command: connecting, then each answer."""
ASK_EVERY: Final = 10.0
"""Seconds between discovery requests, at most."""


class Found(NamedTuple):
    ip: str
    version: float


class LanError(Exception):
    pass


_FOUND: dict[str, Found] = {}
"""What every `Lan` in the process heard. A device's answer to a discovery request reaches one
socket on the port, not each: a setup flow beside a running driver hears it through the driver's."""


class Lan:
    """Listens for broadcasts once `listen` is called, until `close`."""

    def __init__(self, ports: tuple[int, ...] = PORTS, broadcast: str = "255.255.255.255") -> None:
        self._ports = ports
        self._broadcast = broadcast
        self._found = _FOUND
        self._transports: list[asyncio.DatagramTransport] = []
        self._asked = -ASK_EVERY

    async def listen(self) -> None:
        loop = asyncio.get_running_loop()
        for port in self._ports:
            try:
                transport, _ = await loop.create_datagram_endpoint(
                    lambda: _Listener(self._found),
                    local_addr=("0.0.0.0", port),  # noqa: S104 - broadcasts reach no single address
                    reuse_port=True,
                    allow_broadcast=True,
                )
            except OSError as error:
                log.warning(
                    "can't listen on UDP %d: %s; devices there go through the cloud", port, error
                )
                continue
            self._transports.append(transport)
        self.ask()

    def ask(self) -> None:
        """Asks devices to say where they are, as the app does; protocol 3.5 waits for it."""
        if not self._transports or time.monotonic() - self._asked < ASK_EVERY:
            return
        self._asked = time.monotonic()
        try:
            self._transports[0].sendto(_discovery_request(), (self._broadcast, APP_PORT))
        except OSError as error:
            log.info("can't ask the network for devices: %s", error)

    def where(self, device: str) -> Found | None:
        return self._found.get(device)

    def close(self) -> None:
        for transport in self._transports:
            transport.close()
        self._transports.clear()

    async def set(self, device: LinkedDevice, found: Found, dps: dict[int, object]) -> None:
        """All at once, by data point number; returns once the device answers, raises LanError."""
        await asyncio.to_thread(_ask, device, found, lambda tuya: tuya.set_multiple_values(dps))

    async def status(self, device: LinkedDevice, found: Found) -> dict[str, object]:
        """Its data points by id, as it reports them now; raises LanError."""
        answer = await asyncio.to_thread(_ask, device, found, lambda tuya: tuya.status())
        if not isinstance(dps := answer.get("dps"), dict):
            raise LanError(f"{found.ip}: no data points in its status")
        return {str(dp): value for dp, value in dps.items()}


def _ask(
    device: LinkedDevice, found: Found, request: Callable[[tinytuya.Device], object]
) -> dict[str, Any]:
    """Over a connection of its own: some devices take one at a time."""
    tuya = tinytuya.Device(
        device.id,
        address=found.ip,
        local_key=device.local_key,
        version=found.version,
        connection_timeout=TIMEOUT,
        connection_retry_limit=1,
        connection_retry_delay=0,
        send_retry_limit=0,
    )
    try:
        answer = request(tuya)
    except Exception as error:  # tinytuya raises whatever its socket and parsing hit
        raise LanError(f"{found.ip}: {type(error).__name__}: {error}") from error
    finally:
        tuya.close()
    if not isinstance(answer, dict):
        return {}
    if "Error" in answer:
        raise LanError(f"{found.ip}: {answer['Error']}")
    return answer


class _Listener(asyncio.DatagramProtocol):
    def __init__(self, found: dict[str, Found]) -> None:
        self._found = found

    def datagram_received(self, data: bytes, addr: tuple[str | int, int]) -> None:
        try:
            heard = json.loads(tinytuya.decrypt_udp(data))
            device, version = str(heard["gwId"]), float(heard["version"])
        except Exception:  # anything else on these ports, an app's request too
            return
        ip = str(heard.get("ip") or addr[0])
        if self._found.get(device) != (found := Found(ip, version)):
            log.info("%s is at %s, protocol %s", device, ip, version)
            self._found[device] = found


def _discovery_request() -> bytes:
    body = json.dumps({"from": "app", "ip": _own_ip()}).encode()
    request = tinytuya.TuyaMessage(
        0, tinytuya.REQ_DEVINFO, None, body, 0, True, tinytuya.PREFIX_6699_VALUE, True
    )
    packed: bytes = tinytuya.pack_message(request, hmac_key=tinytuya.udpkey)
    return packed


def _own_ip() -> str:
    """The address of the default route's interface; connecting UDP sends nothing."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(("192.0.2.1", 9))  # TEST-NET-1: never routed anywhere real
            return str(probe.getsockname()[0])
        except OSError:
            return "0.0.0.0"  # noqa: S104 - no route; devices answer by broadcast anyway
