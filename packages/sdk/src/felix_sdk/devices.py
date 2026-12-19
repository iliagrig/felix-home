"""Device drivers: a vendor's devices, behind one port. See docs/architecture/devices.md."""

from collections.abc import Mapping, Sequence
from enum import StrEnum
from typing import Protocol, runtime_checkable

from felix_protocol import Device, DeviceState, Target


class DeviceUnreachableError(Exception):
    """The device didn't answer, or answered with an error. The message is for the log."""


@runtime_checkable
class DeviceDriver(Protocol):
    """Reaches one vendor's devices. Unlike other ports', every enabled driver runs, on the role
    whose config file names it."""

    async def devices(self) -> Sequence[Device]:
        """Those it reaches, as the vendor's app names them."""
        ...

    async def set(self, device: str, state: DeviceState) -> None:
        """Returns once the device reports `state`; raises DeviceUnreachableError."""
        ...

    async def state(self, device: str) -> DeviceState:
        """As the device reports it now; raises DeviceUnreachableError."""
        ...


class DeviceFailure(StrEnum):
    """Why a device failed."""

    UNREACHABLE = "unreachable"
    """The device didn't answer."""
    OFFLINE = "offline"
    """The node that reaches it isn't connected."""


class Home(Protocol):
    """The home's devices, as the caller's node sees them. The hub provides it."""

    @property
    def devices(self) -> Sequence[Device]:
        """Every device the hub knows, ids as `<driver>:<id>`."""
        ...

    def find(self, target: Target) -> list[Device]:
        """Those `target` names: in its room, else in the caller's node's, else in the home."""
        ...

    async def set(
        self, devices: Sequence[Device], state: DeviceState
    ) -> Mapping[str, DeviceFailure]:
        """Sets them all at once; returns those that failed, by id."""
        ...

    async def states(self, devices: Sequence[Device]) -> Mapping[str, DeviceState | DeviceFailure]:
        """Reads them all at once, by id."""
        ...
