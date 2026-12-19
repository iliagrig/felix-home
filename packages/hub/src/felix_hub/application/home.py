"""The home's devices: who reaches each, setting and reading them. See
docs/architecture/devices.md."""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import Final, Protocol

from felix_protocol import Actor, Device, DeviceState, Target
from felix_sdk import DeviceFailure, DeviceUnreachableError

log = logging.getLogger(__name__)

HUB: Final = "(hub)"
"""Who reaches the devices of the hub's own drivers: no node can be called that."""
SET_WITHIN: Final = 5.0
"""Seconds a device has to report its new state, the way to it included."""
READ_WITHIN: Final = 5.0
"""Seconds a device has to report its state, the way to it included."""


class DeviceLink(Protocol):
    """The way to an owner's devices: the hub's own drivers, or a node's."""

    async def set(self, device: str, state: DeviceState) -> None:
        """Raises DeviceUnreachableError."""
        ...

    async def state(self, device: str) -> DeviceState:
        """Raises DeviceUnreachableError."""
        ...


class DeviceStore(Protocol):
    """Keeps each owner's devices across restarts: with its node away, they're still known."""

    def load(self) -> Mapping[str, Sequence[Device]]: ...

    def save(self, owners: Mapping[str, Sequence[Device]]) -> None: ...


class Registry:
    """Every device reported, by whoever reaches it; and each node's room."""

    def __init__(self, store: DeviceStore | None = None) -> None:
        self._store = store
        self._devices: dict[str, Device] = {}
        self._owners: dict[str, str] = {}
        """Of each device, by its id."""
        self._links: dict[str, DeviceLink] = {}
        """Of the owners connected."""
        self._rooms: dict[str, str] = {}
        """Of the nodes that have one."""
        for owner, devices in (store.load() if store else {}).items():
            self._add(owner, devices)

    @property
    def devices(self) -> list[Device]:
        return list(self._devices.values())

    def report(self, owner: str, devices: Sequence[Device], link: DeviceLink) -> None:
        """`owner`'s devices from now on, in place of those it reported before."""
        for gone in [device for device, by in self._owners.items() if by == owner]:
            del self._devices[gone], self._owners[gone]
        self._add(owner, devices)
        self._links[owner] = link
        self._save()

    def gone(self, owner: str, link: DeviceLink) -> None:
        """`owner` can't be reached through `link` any more; its devices stay known."""
        if self._links.get(owner) is link:
            del self._links[owner]

    def _add(self, owner: str, devices: Sequence[Device]) -> None:
        for device in devices:
            if (other := self._owners.get(device.id)) not in {None, owner}:
                log.warning("%s reaches %s too; %s no longer does", owner, device.id, other)
            self._devices[device.id] = device
            self._owners[device.id] = owner

    def _save(self) -> None:
        if self._store is None:
            return
        owners: dict[str, list[Device]] = {}
        for device, owner in self._owners.items():
            owners.setdefault(owner, []).append(self._devices[device])
        try:
            self._store.save(owners)
        except Exception:
            log.exception("can't keep the devices: after a restart, a node away has none")

    def place(self, node: str, room: str | None) -> None:
        """`node`'s room: «выключи свет» said there means that room."""
        if room is None:
            self._rooms.pop(node, None)
        else:
            self._rooms[node] = room

    def of(self, actor: Actor) -> HomeView:
        """The home as `actor`'s node sees it."""
        return HomeView(self, self._rooms.get(actor.node))

    async def set(self, device: str, state: DeviceState) -> DeviceFailure | None:
        return await self._through(device, lambda link: link.set(device, state), SET_WITHIN)

    async def state(self, device: str) -> DeviceState | DeviceFailure:
        return await self._through(device, lambda link: link.state(device), READ_WITHIN)

    async def _through[T](
        self, device: str, ask: Callable[[DeviceLink], Awaitable[T]], within: float
    ) -> T | DeviceFailure:
        link = self._links.get(self._owners.get(device, ""))
        if link is None:
            return DeviceFailure.OFFLINE
        try:
            async with asyncio.timeout(within):
                return await ask(link)
        except DeviceUnreachableError as error:
            log.info("%s: unreachable: %s", device, error)
            return DeviceFailure.UNREACHABLE
        except TimeoutError:
            log.info("%s: unreachable: no answer within %g s", device, within)
            return DeviceFailure.UNREACHABLE


class HomeView:
    """A command's `ctx.home`."""

    def __init__(self, registry: Registry, room: str | None) -> None:
        self._registry = registry
        self._room = room

    @property
    def devices(self) -> list[Device]:
        return self._registry.devices

    def find(self, target: Target) -> list[Device]:
        devices = self._registry.devices
        if target.device is not None:
            named = [device for device in devices if _same(device.name, target.device)]
            if target.room is not None:
                return [device for device in named if _same(device.room, target.room)]
            here = [device for device in named if _same(device.room, self._room)]
            return here or named
        room = target.room or self._room
        return [
            device
            for device in devices
            if device.kind == target.kind and (room is None or _same(device.room, room))
        ]

    async def set(
        self, devices: Sequence[Device], state: DeviceState
    ) -> Mapping[str, DeviceFailure]:
        failures = await asyncio.gather(
            *(self._registry.set(device.id, state) for device in devices)
        )
        return {
            device.id: failure
            for device, failure in zip(devices, failures, strict=True)
            if failure is not None
        }

    async def states(self, devices: Sequence[Device]) -> Mapping[str, DeviceState | DeviceFailure]:
        states = await asyncio.gather(*(self._registry.state(device.id) for device in devices))
        return {device.id: state for device, state in zip(devices, states, strict=True)}


def _same(name: str | None, other: str | None) -> bool:
    """As said, not as typed: «ё» counts as «е», and case doesn't count."""  # noqa: RUF002
    if name is None or other is None:
        return False
    return _plain(name) == _plain(other)


def _plain(name: str) -> str:
    return " ".join(name.casefold().replace("ё", "е").split())  # noqa: RUF001 - Russian
