import asyncio

import pytest
from pydantic import JsonValue

from felix_protocol import ErrorCode
from felix_sdk import Colour, CommandError, Device, DeviceFailure, DeviceKind, DeviceState, Feature
from felix_sdk.testing import FakeContext, FakeHome
from felix_skill_devices import plugin

SWITCH = plugin.commands["devices.switch"]
STATE = plugin.commands["devices.state"]
ADJUST = plugin.commands["devices.adjust"]
KNOWN = plugin.commands["devices.known"]

LIGHTS = frozenset(Feature)
CHANDELIER = Device(
    id="tuya:1", name="Люстра", room="Гостиная", kind=DeviceKind.LIGHT, features=LIGHTS
)
STRIP = Device(id="tuya:2", name="Лента", room="Гостиная", kind=DeviceKind.LIGHT, features=LIGHTS)
KITCHEN = Device(id="tuya:3", name="Свет", room="Кухня", kind=DeviceKind.LIGHT)
GARLAND = Device(id="tuya:4", name="Гирлянда", room="Гостиная", kind=DeviceKind.PLUG)
HOME = (CHANDELIER, STRIP, KITCHEN, GARLAND)


def switch(home: FakeHome, args: JsonValue) -> JsonValue:
    return asyncio.run(SWITCH.run(FakeContext(home=home), args))


def test_a_device_is_switched_by_its_name() -> None:
    home = FakeHome(HOME)
    result = switch(home, {"on": True, "target": {"device": "Люстра"}})
    assert result == {"kind": "devices_switched", "on": True, "count": 1}
    assert home.sets == [("tuya:1", DeviceState(on=True))]


def test_a_kind_is_switched_in_the_speakers_room() -> None:
    home = FakeHome(HOME, room="Гостиная")
    result = switch(home, {"on": False, "target": {"kind": "light"}})
    assert result == {"kind": "devices_switched", "on": False, "count": 2}
    assert [device for device, _ in home.sets] == ["tuya:1", "tuya:2"]


def test_a_kind_in_a_room_named() -> None:
    home = FakeHome(HOME, room="Гостиная")
    switch(home, {"on": False, "target": {"kind": "light", "room": "Кухня"}})
    assert [device for device, _ in home.sets] == ["tuya:3"]


def test_nothing_of_that_kind_there() -> None:
    home = FakeHome(HOME, room="Кухня")
    assert switch(home, {"on": True, "target": {"kind": "plug"}}) == {"kind": "no_devices"}
    assert home.sets == []


def test_the_first_device_that_fails_is_named() -> None:
    home = FakeHome(HOME, room="Гостиная", failures={"tuya:2": DeviceFailure.UNREACHABLE})
    result = switch(home, {"on": True, "target": {"kind": "light"}})
    assert result == {"kind": "device_unreachable", "name": "Лента"}
    assert [device for device, _ in home.sets] == ["tuya:1"]


def test_a_node_away_takes_its_devices_with_it() -> None:
    home = FakeHome(HOME, failures={"tuya:1": DeviceFailure.OFFLINE})
    result = switch(home, {"on": True, "target": {"device": "Люстра"}})
    assert result == {"kind": "devices_offline"}


@pytest.mark.parametrize(
    "target", [{}, {"device": "Люстра", "kind": "light"}, {"room": "Кухня"}, {"kind": "kettle"}]
)
def test_a_target_names_a_device_or_a_kind(target: JsonValue) -> None:
    with pytest.raises(CommandError) as error:
        switch(FakeHome(HOME), {"on": True, "target": target})
    assert error.value.code == ErrorCode.INVALID_ARGS


def state(home: FakeHome, target: JsonValue) -> JsonValue:
    return asyncio.run(STATE.run(FakeContext(home=home), {"target": target}))


def test_a_state_names_those_on_and_counts_the_rest() -> None:
    twin = Device(id="tuya:5", name="Лента", room="Гостиная", kind=DeviceKind.LIGHT)
    on = DeviceState(on=True)
    home = FakeHome((*HOME, twin), room="Гостиная", now={"tuya:2": on, "tuya:5": on})
    assert state(home, {"kind": "light"}) == {"kind": "devices_state", "on": ["Лента"], "off": 1}
    assert state(home, {"device": "Люстра"}) == {"kind": "devices_state", "on": [], "off": 1}


def test_a_state_says_the_first_device_that_fails() -> None:
    home = FakeHome(HOME, room="Гостиная", failures={"tuya:2": DeviceFailure.UNREACHABLE})
    assert state(home, {"kind": "light"}) == {"kind": "device_unreachable", "name": "Лента"}
    away = FakeHome(HOME, failures={"tuya:1": DeviceFailure.OFFLINE})
    assert state(away, {"device": "Люстра"}) == {"kind": "devices_offline"}
    assert state(away, {"device": "Торшер"}) == {"kind": "no_devices"}


BLUE = Colour(hue=240)
TO_BLUE: JsonValue = {"colour": {"colour": {"hue": 240}}}
WHITE_AT_60 = DeviceState(on=True, brightness=0.6, white=0.3)


def adjust(home: FakeHome, target: JsonValue, change: JsonValue) -> JsonValue:
    args = {"target": target, **change} if isinstance(change, dict) else {}
    return asyncio.run(ADJUST.run(FakeContext(home=home), args))


def test_a_light_named_turns_on_in_the_shade_at_its_brightness() -> None:
    home = FakeHome(HOME, now={"tuya:1": WHITE_AT_60.model_copy(update={"on": False})})
    assert adjust(home, {"device": "Люстра"}, TO_BLUE) == {"kind": "devices_adjusted", "count": 1}
    assert home.sets == [("tuya:1", DeviceState(on=True, brightness=0.6, colour=BLUE))]


def test_a_kind_means_the_lights_on() -> None:
    home = FakeHome(HOME, room="Гостиная", now={"tuya:2": WHITE_AT_60})
    adjust(home, {"kind": "light"}, {"brightness": {"level": 0.3}})
    assert home.sets == [("tuya:2", DeviceState(on=True, brightness=0.3, white=0.3))]


def test_a_kind_with_nothing_on_means_its_only_light_or_felix_asks() -> None:
    home = FakeHome(HOME, room="Кухня")
    with_one = FakeHome((*HOME, KITCHEN.model_copy(update={"features": LIGHTS})), room="Кухня")
    adjust(with_one, {"kind": "light"}, TO_BLUE)
    assert with_one.sets == [("tuya:3", DeviceState(on=True, colour=BLUE))]
    assert adjust(FakeHome(HOME, room="Гостиная"), {"kind": "light"}, TO_BLUE) == {
        "kind": "which_device"
    }
    assert adjust(home, {"kind": "light"}, TO_BLUE) == {"kind": "cant_adjust", "name": "Свет"}


@pytest.mark.parametrize(
    ("now", "step", "brightness"),
    [(0.6, 0.25, 0.85), (0.9, 0.25, 1.0), (0.2, -0.25, 0.01), (None, -0.25, 0.75)],
)
def test_a_step_goes_from_the_brightness_the_light_reports(
    now: float | None, step: float, brightness: float
) -> None:
    home = FakeHome(HOME, now={"tuya:1": DeviceState(on=True, brightness=now)})
    adjust(home, {"device": "Люстра"}, {"brightness": {"step": step}})
    assert home.sets == [("tuya:1", DeviceState(on=True, brightness=brightness))]


def test_a_light_that_doesnt_answer_is_named() -> None:
    home = FakeHome(HOME, failures={"tuya:1": DeviceFailure.UNREACHABLE})
    assert adjust(home, {"device": "Люстра"}, TO_BLUE) == {
        "kind": "device_unreachable",
        "name": "Люстра",
    }


def test_a_change_needs_a_brightness_or_a_shade() -> None:
    with pytest.raises(CommandError) as error:
        adjust(FakeHome(HOME), {"device": "Люстра"}, {})
    assert error.value.code == ErrorCode.INVALID_ARGS
    assert ADJUST.spec.args_schema
    assert ADJUST.spec.args_schema["minProperties"] == 2  # the matcher leaves «сделай X» alone


def test_the_agent_learns_the_names() -> None:
    result = asyncio.run(KNOWN.run(FakeContext(home=FakeHome((CHANDELIER, GARLAND))), None))
    assert result == {
        "devices": [
            {
                "name": "Люстра",
                "room": "Гостиная",
                "kind": "light",
                "features": ["brightness", "colour", "white"],
            },
            {"name": "Гирлянда", "room": "Гостиная", "kind": "plug", "features": []},
        ]
    }


def test_switching_is_matched_with_names_as_x() -> None:
    assert "включи X" in SWITCH.spec.examples
    assert KNOWN.spec.examples == ()
