import asyncio

import pytest
from pydantic import JsonValue

from felix_protocol import ErrorCode
from felix_sdk import CommandError, Device, DeviceFailure, DeviceKind, DeviceState
from felix_sdk.testing import FakeContext, FakeHome
from felix_skill_devices import plugin

SWITCH = plugin.commands["devices.switch"]
STATE = plugin.commands["devices.state"]
KNOWN = plugin.commands["devices.known"]

CHANDELIER = Device(id="tuya:1", name="Люстра", room="Гостиная", kind=DeviceKind.LIGHT)
STRIP = Device(id="tuya:2", name="Лента", room="Гостиная", kind=DeviceKind.LIGHT)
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


def test_the_agent_learns_the_names() -> None:
    result = asyncio.run(KNOWN.run(FakeContext(home=FakeHome((CHANDELIER,))), None))
    assert result == {"devices": [{"name": "Люстра", "room": "Гостиная", "kind": "light"}]}


def test_switching_is_matched_with_names_as_x() -> None:
    assert "включи X" in SWITCH.spec.examples
    assert KNOWN.spec.examples == ()
