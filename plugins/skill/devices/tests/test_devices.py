import asyncio

import pytest
from pydantic import JsonValue

from felix_protocol import ErrorCode
from felix_sdk import CommandError, Device, DeviceFailure, DeviceKind, DeviceState
from felix_sdk.testing import FakeContext, FakeHome
from felix_skill_devices import plugin

SWITCH = plugin.commands["devices.switch"]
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


def test_the_agent_learns_the_names() -> None:
    result = asyncio.run(KNOWN.run(FakeContext(home=FakeHome((CHANDELIER,))), None))
    assert result == {"devices": [{"name": "Люстра", "room": "Гостиная", "kind": "light"}]}


def test_switching_is_matched_with_names_as_x() -> None:
    assert "включи X" in SWITCH.spec.examples
    assert KNOWN.spec.examples == ()
