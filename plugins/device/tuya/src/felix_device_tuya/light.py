"""A light's state as Tuya's data points have it, on the LAN or through the cloud, and back.

A light shows a white, at `bright_value`, or a colour, whose value is its brightness: `work_mode`
says which.
"""

import json
from collections.abc import Mapping
from typing import Final

import tinytuya

from felix_device_tuya.linked import LinkedDevice, Point
from felix_sdk import Colour, DeviceState, Feature

WHITE: Final = "white"
COLOUR: Final = "colour"
LEAST: Final = 0.01
"""Of the brightness: a light set to 0 shows nothing, yet reports itself on."""
RGB8: Final = 255
"""The highest saturation of the older bulbs, whose LAN colour is RGB and HSV in bytes."""


def features(device: LinkedDevice) -> frozenset[Feature]:
    points = {
        Feature.BRIGHTNESS: device.brightness,
        Feature.WHITE: device.white,
        Feature.COLOUR: device.colour,
    }
    return frozenset(feature for feature, point in points.items() if point is not None)


def commands(device: LinkedDevice, state: DeviceState) -> dict[Point, object]:
    """The values to send, as the cloud takes them; what `state` leaves None isn't sent."""
    values: dict[Point, object] = {}
    if state.on is not None:
        values[Point(code=device.switch, dp=device.dp)] = state.on
    if state.colour is not None and (point := device.colour):
        level = state.brightness if state.brightness is not None else 1.0
        values[point] = {
            "h": round(state.colour.hue) % 360,
            "s": round(state.colour.saturation * point.high),
            "v": max(round(LEAST * point.high), round(level * point.high)),
        }
        if device.mode:
            values[device.mode] = COLOUR
        return values
    if state.white is not None and (point := device.white):
        values[point] = point.low + round(state.white * (point.high - point.low))
        if device.mode:
            values[device.mode] = WHITE
    if state.brightness is not None and (point := device.brightness):
        values[point] = min(point.high, max(point.low, round(state.brightness * point.high)))
    return values


def on_lan(values: Mapping[Point, object]) -> dict[int, object] | None:
    """By data point number; None if one of them isn't on the LAN."""
    if any(point.dp is None for point in values):
        return None
    return {point.dp: _lan(point, value) for point, value in values.items() if point.dp is not None}


def in_cloud(values: Mapping[Point, object]) -> dict[str, object]:
    """By code; a colour as the cloud takes it, a JSON string."""
    return {
        point.code: json.dumps(value) if isinstance(value, dict) else value
        for point, value in values.items()
    }


def from_lan(device: LinkedDevice, dps: Mapping[str, object]) -> dict[str, object]:
    """By code, as the cloud reports them."""
    points = [Point(code=device.switch, dp=device.dp), *_points(device)]
    return {point.code: dps[str(point.dp)] for point in points if str(point.dp) in dps}


def state(device: LinkedDevice, values: Mapping[str, object]) -> DeviceState:
    """From the values by code, a colour as a JSON string or as the LAN's hex; ValueError if
    the switch isn't among them."""
    if (on := values.get(device.switch)) is None:
        raise ValueError(f"no {device.switch} in its status")
    mode = values.get(device.mode.code) if device.mode else None
    if mode == COLOUR and device.colour and (colour := values.get(device.colour.code)):
        hue, saturation, value = _hsv(colour, device.colour.high)
        return DeviceState(
            on=bool(on),
            brightness=_within(value),
            colour=Colour(hue=round(hue, 1) % 360, saturation=_within(saturation, 0)),
        )
    brightness = white = None
    if device.brightness and isinstance(level := values.get(device.brightness.code), int):
        brightness = _within(level / device.brightness.high)
    if (
        mode in {WHITE, None}
        and device.white
        and isinstance(temp := values.get(device.white.code), int)
    ):
        span = device.white.high - device.white.low
        white = _within((temp - device.white.low) / span, 0) if span else None
    return DeviceState(on=bool(on), brightness=brightness, white=white)


def _points(device: LinkedDevice) -> list[Point]:
    points = [device.mode, device.brightness, device.white, device.colour]
    return [point for point in points if point is not None]


def _lan(point: Point, value: object) -> object:
    """A colour as the LAN has it: hex, its layout by the range."""
    if not isinstance(value, dict):
        return value
    hexformat = "rgb8" if point.high <= RGB8 else "hsv16"
    hue, saturation, level = value["h"] / 360, value["s"] / point.high, value["v"] / point.high
    return tinytuya.BulbDevice.hsv_to_hexvalue(hue, saturation, level, hexformat)


def _hsv(colour: object, high: int) -> tuple[float, float, float]:
    """Hue in degrees, saturation and value from 0 to 1."""
    if isinstance(colour, str) and colour.startswith("{"):
        parsed = json.loads(colour)
        return float(parsed["h"]), parsed["s"] / high, parsed["v"] / high
    if isinstance(colour, str):
        hue, saturation, value = tinytuya.BulbDevice.hexvalue_to_hsv(colour)
        return hue * 360, saturation, value
    raise ValueError(f"a colour as {colour!r}")


def _within(value: float, least: float = LEAST) -> float:
    return round(min(1.0, max(least, value)), 3)
