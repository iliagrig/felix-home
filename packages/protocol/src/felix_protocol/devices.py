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


class Feature(StrEnum):
    """What a device can do beyond on and off."""

    BRIGHTNESS = "brightness"
    COLOUR = "colour"
    WHITE = "white"
    """From warm to cold."""


class Device(BaseModel, frozen=True):
    """A device as its vendor's app names it."""

    id: str = Field(min_length=1)
    """Unique among its driver's; the hub knows it as `<driver>:<id>`."""
    name: str = Field(min_length=1, examples=["Люстра"])
    room: str | None = Field(default=None, examples=["Гостиная"])
    kind: DeviceKind
    features: frozenset[Feature] = frozenset()


class Colour(BaseModel, frozen=True):
    hue: float = Field(ge=0, lt=360, description="Degrees: 0 red, 120 green, 240 blue")
    saturation: float = Field(default=1, ge=0, le=1, description="0 white to 1 the full colour")


class DeviceState(BaseModel, frozen=True):
    """What to set, or what a device reports; None leaves it as it is, or isn't known. A light
    shows a colour or a white, not both."""

    on: bool | None = None
    brightness: float | None = Field(default=None, ge=0.01, le=1)
    colour: Colour | None = None
    white: float | None = Field(default=None, ge=0, le=1, description="0 warm to 1 cold")

    @model_validator(mode="after")
    def _shows_one(self) -> DeviceState:
        if self.colour is not None and self.white is not None:
            raise ValueError("a colour or a white, not both")
        return self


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


class BrightnessChange(BaseModel, frozen=True):
    """To a level, or by a step from the level the device reports."""

    level: float | None = Field(default=None, ge=0.01, le=1, description="0.01 to 1")
    step: float | None = Field(default=None, ge=-1, le=1, description="Up or down from now")

    @model_validator(mode="after")
    def _says_one(self) -> BrightnessChange:
        if (self.level is None) == (self.step is None):
            raise ValueError("a level or a step, not both")
        return self


Brightness = Annotated[
    BrightnessChange,
    Field(
        description="A level, or a step up or down",
        json_schema_extra={"format": "brightness"},
    ),
]
"""«30 процентов», «на полную» as a level; «ярче», «приглуши» as a step. See
docs/architecture/devices.md#api."""


class Tone(BaseModel, frozen=True):
    """A colour, or a white."""

    colour: Colour | None = None
    white: float | None = Field(default=None, ge=0, le=1, description="0 warm to 1 cold")

    @model_validator(mode="after")
    def _says_one(self) -> Tone:
        if (self.colour is None) == (self.white is None):
            raise ValueError("a colour or a white, not both")
        return self


Shade = Annotated[
    Tone,
    Field(
        description="A colour by its hue, or a white from warm to cold",
        json_schema_extra={"format": "shade"},
    ),
]
"""«синим» as a colour; «тёплый», «белый», «холодный» as a white."""
