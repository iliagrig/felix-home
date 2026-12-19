"""Device drivers: a vendor's devices, behind one port. See docs/architecture/devices.md."""

from collections.abc import Sequence
from typing import Protocol, runtime_checkable

from felix_protocol import Device, DeviceState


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
