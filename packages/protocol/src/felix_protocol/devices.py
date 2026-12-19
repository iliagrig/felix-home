"""Devices at home, as drivers report them. See docs/architecture/devices.md."""

from enum import StrEnum

from pydantic import BaseModel, Field


class DeviceKind(StrEnum):
    LIGHT = "light"
    """Bulbs, strips, lamps."""
    PLUG = "plug"
    """Sockets and power strips."""
    SWITCH = "switch"
    """Wall switches."""


class Device(BaseModel, frozen=True):
    """A device as its vendor's app names it."""

    id: str = Field(min_length=1)
    """Unique among its driver's; the hub knows it as `<driver>:<id>`."""
    name: str = Field(min_length=1, examples=["Люстра"])
    room: str | None = Field(default=None, examples=["Гостиная"])
    kind: DeviceKind


class DeviceState(BaseModel, frozen=True):
    """What to set; None leaves it as it is."""

    on: bool | None = None
