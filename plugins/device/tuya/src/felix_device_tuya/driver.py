"""Each command on the home network first, then through the cloud if allowed."""

import asyncio
import logging
from collections.abc import Callable
from typing import Final, Protocol

from felix_device_tuya.cloud import CloudError
from felix_device_tuya.lan import Found, LanError
from felix_device_tuya.linked import Linked, LinkedDevice, Store
from felix_sdk import Device, DeviceState, DeviceUnreachableError

log = logging.getLogger(__name__)

CLOUD_WITHIN: Final = 2.5
"""Seconds for a command through the cloud: the LAN took up to 2 of the hub's 5."""
REFRESH_WITHIN: Final = 30.0
"""Seconds for names, rooms and keys from the cloud at start; then the ones kept."""


class CloudPort(Protocol):
    async def devices(self) -> tuple[list[LinkedDevice], list[str]]: ...

    async def send(self, device: str, code: str, value: object) -> None: ...


class LanPort(Protocol):
    async def listen(self) -> None: ...

    def ask(self) -> None: ...

    def where(self, device: str) -> Found | None: ...

    async def set(self, device: LinkedDevice, found: Found, on: bool) -> None: ...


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

    async def devices(self) -> list[Device]:
        """At first, refreshed from the cloud: names, rooms and keys change in the app."""
        if self._started is None:
            self._started = asyncio.create_task(self._start())
        await asyncio.shield(self._started)
        return [
            Device(id=device.id, name=device.name, room=device.room, kind=device.kind)
            for device in self._devices.values()
        ]

    async def set(self, device: str, state: DeviceState) -> None:
        if state.on is None:
            return
        if (linked := self._devices.get(device)) is None:
            raise DeviceUnreachableError(f"no Tuya device {device}: run felix-tuya link again")
        try:
            await self._set_local(linked, state.on)
        except LanError as error:
            if not self._use_cloud:
                raise DeviceUnreachableError(f"{linked.name}: {error}") from None
            log.info("%s: %s; through the cloud", linked.name, error)
        else:
            return
        try:
            async with asyncio.timeout(CLOUD_WITHIN):
                await self._cloud.send(linked.id, linked.switch, state.on)
        except (CloudError, TimeoutError) as error:
            why = str(error) or f"no answer within {CLOUD_WITHIN:g} s"
            raise DeviceUnreachableError(f"{linked.name}: the cloud: {why}") from None

    async def _set_local(self, linked: LinkedDevice, on: bool) -> None:
        if linked.dp is None:
            raise LanError("takes commands only through the cloud")
        if (found := self._lan.where(linked.id)) is None:
            self._lan.ask()
            raise LanError("not heard on this network")
        await self._lan.set(linked, found, on)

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
