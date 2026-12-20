"""Each command and read on the home network first, then through the cloud if allowed."""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Final, Protocol

from felix_device_tuya import light
from felix_device_tuya.cloud import CloudError
from felix_device_tuya.lan import Found, LanError
from felix_device_tuya.linked import Linked, LinkedDevice, Store
from felix_sdk import Device, DeviceState, DeviceUnreachableError

log = logging.getLogger(__name__)

CLOUD_WITHIN: Final = 2.5
"""Seconds for a command or read through the cloud: the LAN took up to 2 of the hub's 5."""
LAN_AGAIN_AFTER: Final = 600.0
"""Seconds a device that failed on the LAN goes straight to the cloud: each try there costs up
to 2 s, and some devices refuse local connections for good."""
REFRESH_WITHIN: Final = 30.0
"""Seconds for names, rooms and keys from the cloud at start; then the ones kept."""


class CloudPort(Protocol):
    async def devices(self) -> tuple[list[LinkedDevice], list[tuple[str, str]]]: ...

    async def send(self, device: str, values: dict[str, object]) -> None: ...

    async def status(self, device: str) -> dict[str, object]: ...


class LanPort(Protocol):
    async def listen(self) -> None: ...

    def ask(self) -> None: ...

    def where(self, device: str) -> Found | None: ...

    async def set(self, device: LinkedDevice, found: Found, dps: dict[int, object]) -> None: ...

    async def status(self, device: LinkedDevice, found: Found) -> dict[str, object]: ...


class Tuya:
    def __init__(
        self, linked: Linked, store: Store, cloud: CloudPort, lan: LanPort, *, use_cloud: bool
    ) -> None:
        self._devices = {device.id: device for device in linked.devices}
        self._store = store
        self._cloud = cloud
        self._lan = lan
        self._use_cloud = use_cloud
        self._started: asyncio.Task[None] | None = None
        self._failed: dict[str, float] = {}
        """When each device last failed on the LAN, by id."""

    async def devices(self) -> list[Device]:
        """At first, refreshed from the cloud: names, rooms and keys change in the app."""
        if self._started is None:
            self._started = asyncio.create_task(self._start())
        await asyncio.shield(self._started)
        return [
            Device(
                id=device.id,
                name=device.name,
                room=device.room,
                kind=device.kind,
                features=light.features(device),
            )
            for device in self._devices.values()
        ]

    async def set(self, device: str, state: DeviceState) -> None:
        linked = self._linked(device)
        if not (values := light.commands(linked, state)):
            return
        dps = light.on_lan(values)
        await self._either(
            linked,
            None if dps is None else lambda found: self._lan.set(linked, found, dps),
            lambda: self._cloud.send(linked.id, light.in_cloud(values)),
        )

    async def state(self, device: str) -> DeviceState:
        linked = self._linked(device)
        return await self._either(
            linked, lambda found: self._read_lan(linked, found), lambda: self._read_cloud(linked)
        )

    def _linked(self, device: str) -> LinkedDevice:
        if (linked := self._devices.get(device)) is None:
            raise DeviceUnreachableError(f"no Tuya device {device}: run felix setup tuya again")
        return linked

    async def _read_lan(self, linked: LinkedDevice, found: Found) -> DeviceState:
        dps = await self._lan.status(linked, found)
        try:
            return light.state(linked, light.from_lan(linked, dps))
        except ValueError as error:
            raise LanError(f"{found.ip}: {error}") from None

    async def _read_cloud(self, linked: LinkedDevice) -> DeviceState:
        try:
            return light.state(linked, await self._cloud.status(linked.id))
        except ValueError as error:
            raise CloudError(str(error)) from None

    async def _either[T](
        self,
        linked: LinkedDevice,
        lan: Callable[[Found], Awaitable[T]] | None,
        cloud: Callable[[], Awaitable[T]],
    ) -> T:
        """On the LAN, else through the cloud; raises DeviceUnreachableError. `lan` None: a data
        point isn't on the LAN."""
        try:
            return await self._on_lan(linked, lan)
        except LanError as error:
            if not self._use_cloud:
                raise DeviceUnreachableError(f"{linked.name}: {error}") from None
            log.info("%s: %s; through the cloud", linked.name, error)
        try:
            async with asyncio.timeout(CLOUD_WITHIN):
                return await cloud()
        except (CloudError, TimeoutError) as error:
            why = str(error) or f"no answer within {CLOUD_WITHIN:g} s"
            raise DeviceUnreachableError(f"{linked.name}: the cloud: {why}") from None

    async def _on_lan[T](
        self, linked: LinkedDevice, lan: Callable[[Found], Awaitable[T]] | None
    ) -> T:
        if linked.dp is None or lan is None:
            raise LanError("takes this only through the cloud")
        failed = self._failed.get(linked.id)
        if self._use_cloud and failed is not None and time.monotonic() - failed < LAN_AGAIN_AFTER:
            raise LanError(f"failed on this network {time.monotonic() - failed:.0f} s ago")
        if (found := self._lan.where(linked.id)) is None:
            self._lan.ask()
            raise LanError("not heard on this network")
        try:
            answer = await lan(found)
        except LanError:
            self._failed[linked.id] = time.monotonic()
            raise
        self._failed.pop(linked.id, None)
        return answer

    async def _start(self) -> None:
        await self._lan.listen()
        try:
            async with asyncio.timeout(REFRESH_WITHIN):
                devices, _ = await self._cloud.devices()
        except (CloudError, TimeoutError) as error:
            log.warning("devices as linked, the cloud didn't answer: %s", error or "timeout")
            return
        self._devices = {device.id: device for device in devices}
        try:
            await asyncio.to_thread(self._store.change, _with(devices))
        except Exception:
            log.exception("can't keep the devices: the next start asks the cloud again")


def _with(devices: list[LinkedDevice]) -> Callable[[Linked], Linked]:
    return lambda linked: linked.model_copy(update={"devices": tuple(devices)})
