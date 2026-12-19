"""Devices: lights, plugs and switches, through whichever driver reaches them. See
docs/architecture/devices.md."""

from collections.abc import Mapping, Sequence

from pydantic import BaseModel

from felix_sdk import (
    Context,
    Device,
    DeviceFailure,
    DeviceKind,
    DevicesOffline,
    DevicesState,
    DevicesSwitched,
    DeviceState,
    DeviceTarget,
    DeviceUnreachable,
    NoDevices,
    OnOff,
    Plugin,
)

plugin = Plugin("devices")


class Switch(BaseModel):
    on: OnOff
    target: DeviceTarget


class Ask(BaseModel):
    target: DeviceTarget


class Known(BaseModel):
    name: str
    room: str | None
    kind: DeviceKind


class Home(BaseModel):
    devices: list[Known]


@plugin.command(
    examples=[
        # Names and rooms are heard as X: «включи люстру» is «включи X».
        "turn on the X",
        "turn off the X",
        "turn off the lights in the X",
        "switch on the light",
        "включи X",
        "выключи X",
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
    """The home's devices: each one's name, room and kind, to name them in the other
    commands."""
    return Home(
        devices=[
            Known(name=device.name, room=device.room, kind=device.kind)
            for device in ctx.home.devices
        ]
    )
