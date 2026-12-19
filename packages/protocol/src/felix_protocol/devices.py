"""Devices at home, as drivers report them. See docs/architecture/devices.md."""

from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, Field, model_validator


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


class Target(BaseModel, frozen=True):
    """The devices a phrase names: one by its name, or every one of a kind. In `room`, else in
    the caller's node's room, else in the whole home."""

    device: str | None = Field(
        default=None, description="A device's name, as `devices.known` lists it"
    )
    room: str | None = Field(default=None, description="A room's name, as `devices.known` lists it")
    kind: DeviceKind | None = Field(default=None, description="Every device of this kind")

    @model_validator(mode="after")
    def _names_some(self) -> Target:
        if (self.device is None) == (self.kind is None):
            raise ValueError("a device or a kind, not both")
        return self


DeviceTarget = Annotated[
    Target,
    Field(
        # For an LLM, which writes it from its JSON Schema: docs/architecture/agent.md#prompt
        description="A device by its name, or a kind of device; a room, if named",
        json_schema_extra={"format": "device_target"},
    ),
]
"""«люстру» is a device, «свет на кухне» a kind in a room. See
docs/architecture/intents.md#arguments."""

OnOff = Annotated[
    bool,
    Field(
        description="True to turn on, false to turn off",
        json_schema_extra={"format": "on_off"},
    ),
]
"""«включи» or «выключи»."""
