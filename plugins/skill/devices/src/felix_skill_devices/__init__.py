"""Devices: lights, plugs and switches, through whichever driver reaches them. See
docs/architecture/devices.md."""

import asyncio
from collections.abc import Mapping, Sequence

from pydantic import BaseModel, ConfigDict, model_validator

from felix_sdk import (
    Brightness,
    CantAdjust,
    Context,
    Device,
    DeviceFailure,
    DeviceKind,
    DevicesAdjusted,
    DevicesOffline,
    DevicesState,
    DevicesSwitched,
    DeviceState,
    DeviceTarget,
    DeviceUnreachable,
    Feature,
    NoDevices,
    OnOff,
    Plugin,
    Shade,
    WhichDevice,
)

plugin = Plugin("devices")


class Switch(BaseModel):
    on: OnOff
    target: DeviceTarget


class Ask(BaseModel):
    target: DeviceTarget


class Adjust(BaseModel):
    # For the matcher, which hears a phrase without a brightness or a shade as the agent's.
    model_config = ConfigDict(json_schema_extra={"minProperties": 2})

    target: DeviceTarget
    brightness: Brightness | None = None
    colour: Shade | None = None

    @model_validator(mode="after")
    def _changes_some(self) -> Adjust:
        if self.brightness is None and self.colour is None:
            raise ValueError("a brightness, a shade or both")
        return self


class Known(BaseModel):
    name: str
    room: str | None
    kind: DeviceKind
    features: list[Feature]


class Home(BaseModel):
    devices: list[Known]


@plugin.command(
    examples=[
        # Names and rooms are heard as X: «включи люстру» is «включи X».
        "turn on the X",
        "turn off the X",
        "turn off the lights in the X",
        "switch on the light",
        "turn off the light",
        "включи X",
        "выключи X",
        "выключи свет",
        "выключи свет на X",
        "включи свет в X",
        "включи свет",
        "погаси свет",
        "зажги свет",
        "выключи розетку",
    ]
)
async def switch(
    args: Switch, ctx: Context
) -> DevicesSwitched | DeviceUnreachable | DevicesOffline | NoDevices:
    """Turn lights, plugs and switches on or off: one by its name, or every one of a kind; in
    a room, else in the room of the speaker's node, else in the whole home."""
    devices = ctx.home.find(args.target)
    if not devices:
        return NoDevices()
    failed = await ctx.home.set(devices, DeviceState(on=args.on))
    return _failure(devices, failed) or DevicesSwitched(on=args.on, count=len(devices))


@plugin.command(
    examples=[
        "is the X on",
        "is the light on",
        "are the lights on in the X",
        "горит ли X",
        "горит ли свет",
        "горит ли свет на X",
        "X включен или выключен?",
    ]
)
async def state(
    args: Ask, ctx: Context
) -> DevicesState | DeviceUnreachable | DevicesOffline | NoDevices:
    """Whether lights, plugs and switches are on: one by its name, or every one of a kind; in
    a room, else in the room of the speaker's node, else in the whole home."""
    devices = ctx.home.find(args.target)
    if not devices:
        return NoDevices()
    states = await ctx.home.states(devices)
    read = {id_: state for id_, state in states.items() if isinstance(state, DeviceState)}
    failed = {id_: state for id_, state in states.items() if isinstance(state, DeviceFailure)}
    if failure := _failure(devices, failed):
        return failure
    on = [device.name for device in devices if read[device.id].on]
    return DevicesState(on=tuple(dict.fromkeys(on)), off=len(devices) - len(on))


@plugin.command(
    examples=[
        # Levels are heard as X, «яркость X 30 процентов» as «яркость X X процентов»; any shade
        # as blue, «сделай свет тёплым» as «сделай свет синий».
        "make the X blue",
        "make the lights blue",
        "dim the lights",
        "set the lights to 50 percent",
        "сделай X синим",
        "сделай свет синим",
        "сделай X ярче",
        "сделай свет темнее",  # not «приглуши»: it embeds as «погаси»
        "яркость X 30 процентов",
        "свет на полную",
    ]
)
async def adjust(
    args: Adjust, ctx: Context
) -> DevicesAdjusted | CantAdjust | WhichDevice | DeviceUnreachable | DevicesOffline | NoDevices:
    """Set the brightness, colour or white of lights: one by its name, or those of a kind that
    are on; in a room, else in the room of the speaker's node, else in the whole home. A light
    that's off turns on, already in the shade asked for."""
    devices = ctx.home.find(args.target)
    if not devices:
        return NoDevices()
    able = [device for device in devices if _needs(args) <= device.features]
    if not able:
        return CantAdjust(name=devices[0].name)
    states = await ctx.home.states(able)
    read = {id_: state for id_, state in states.items() if isinstance(state, DeviceState)}
    failed = {id_: state for id_, state in states.items() if isinstance(state, DeviceFailure)}
    chosen = able
    if args.target.kind is not None:
        readable = [device for device in able if device.id in read]
        on = [device for device in readable if read[device.id].on]
        if on:
            chosen = on
        elif len(readable) == 1:
            chosen = readable
        elif readable:
            return WhichDevice()
    if failure := _failure(chosen, failed):
        return failure
    sets = await asyncio.gather(
        *(ctx.home.set([device], _adjusted(read[device.id], args)) for device in chosen)
    )
    unset = {id_: failure for done in sets for id_, failure in done.items()}
    return _failure(chosen, unset) or DevicesAdjusted(count=len(chosen))


def _needs(args: Adjust) -> set[Feature]:
    needs = {Feature.BRIGHTNESS} if args.brightness else set()
    if args.colour and args.colour.colour:
        needs.add(Feature.COLOUR)
    if args.colour and args.colour.white is not None:
        needs.add(Feature.WHITE)
    return needs


def _adjusted(now: DeviceState, args: Adjust) -> DeviceState:
    """On, at the brightness it shows unless told another; in the shade asked, else in its own."""
    brightness = now.brightness
    if args.brightness and args.brightness.level is not None:
        brightness = args.brightness.level
    elif args.brightness and args.brightness.step is not None:
        brightness = round(min(1, max(0.01, (now.brightness or 1) + args.brightness.step)), 2)
    colour, white = (
        (args.colour.colour, args.colour.white) if args.colour else (now.colour, now.white)
    )
    return DeviceState(on=True, brightness=brightness, colour=colour, white=white)


def _failure(
    devices: Sequence[Device], failed: Mapping[str, DeviceFailure]
) -> DeviceUnreachable | DevicesOffline | None:
    """Of the first device that failed: whether it's away, or names it."""
    first = next((device for device in devices if device.id in failed), None)
    if first is None:
        return None
    if failed[first.id] is DeviceFailure.OFFLINE:
        return DevicesOffline()
    return DeviceUnreachable(name=first.name)


@plugin.command()
async def known(ctx: Context) -> Home:
    """The home's devices: each one's name, room, kind and features, to name them in the other
    commands."""
    return Home(
        devices=[
            Known(
                name=device.name,
                room=device.room,
                kind=device.kind,
                features=sorted(device.features),
            )
            for device in ctx.home.devices
        ]
    )
