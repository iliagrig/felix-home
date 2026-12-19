import asyncio
from dataclasses import dataclass, field

import pytest

from felix_hub.application.home import HUB, Registry
from felix_protocol import Actor, Device, DeviceKind, DeviceState, Target
from felix_sdk import DeviceUnreachableError, SetFailure

CHANDELIER = Device(id="tuya:1", name="Люстра", room="Гостиная", kind=DeviceKind.LIGHT)
STRIP = Device(id="tuya:2", name="Лента", room="Гостиная", kind=DeviceKind.LIGHT)
KITCHEN = Device(id="tuya:3", name="Свет", room="Кухня", kind=DeviceKind.LIGHT)
HALL = Device(id="tuya:4", name="Свет", room="Коридор", kind=DeviceKind.LIGHT)
GARLAND = Device(id="tuya:5", name="Гирлянда", room="Гостиная", kind=DeviceKind.PLUG)
HOME = (CHANDELIER, STRIP, KITCHEN, HALL, GARLAND)


@dataclass
class FakeLink:
    unreachable: set[str] = field(default_factory=set)
    hangs: bool = False
    sets: list[tuple[str, DeviceState]] = field(default_factory=list)

    async def set(self, device: str, state: DeviceState) -> None:
        if self.hangs:
            await asyncio.Event().wait()
        if device in self.unreachable:
            raise DeviceUnreachableError("no answer")
        self.sets.append((device, state))


def registry(link: FakeLink | None = None, *, room: str | None = None) -> Registry:
    home = Registry()
    home.report(HUB, HOME, link or FakeLink())
    home.place("kitchen", "Кухня")
    if room:
        home.place("speaker", room)
    return home


def found(target: Target, *, room: str | None = None) -> list[str]:
    view = registry(room=room).of(Actor(node="speaker"))
    return [device.id for device in view.find(target)]


def test_a_device_by_its_name_in_any_case() -> None:
    assert found(Target(device="люстра")) == ["tuya:1"]


def test_a_name_twice_means_the_one_in_the_speakers_room() -> None:
    assert found(Target(device="Свет"), room="Коридор") == ["tuya:4"]


def test_a_name_twice_elsewhere_means_both() -> None:
    assert found(Target(device="Свет"), room="Гостиная") == ["tuya:3", "tuya:4"]


def test_a_name_in_a_room_said() -> None:
    assert found(Target(device="Свет", room="кухня")) == ["tuya:3"]


def test_a_kind_in_the_speakers_room() -> None:
    assert found(Target(kind=DeviceKind.LIGHT), room="Гостиная") == ["tuya:1", "tuya:2"]


def test_a_kind_in_a_room_said_wins_over_the_speakers() -> None:
    assert found(Target(kind=DeviceKind.LIGHT, room="Кухня"), room="Гостиная") == ["tuya:3"]


def test_a_kind_from_a_node_without_a_room_means_the_whole_home() -> None:
    assert found(Target(kind=DeviceKind.LIGHT)) == ["tuya:1", "tuya:2", "tuya:3", "tuya:4"]


def test_a_report_replaces_what_its_owner_reported() -> None:
    home = registry()
    home.report(HUB, [GARLAND], FakeLink())
    assert home.devices == [GARLAND]


def test_devices_are_set_through_their_owners_link() -> None:
    link = FakeLink(unreachable={"tuya:2"})
    view = registry(link).of(Actor(node="kitchen"))
    failed = asyncio.run(view.set([CHANDELIER, STRIP], DeviceState(on=True)))
    assert failed == {"tuya:2": SetFailure.UNREACHABLE}
    assert link.sets == [("tuya:1", DeviceState(on=True))]


def test_a_device_nobody_reaches_now_is_offline() -> None:
    home = Registry()
    view = home.of(Actor(node="kitchen"))
    failed = asyncio.run(view.set([CHANDELIER], DeviceState(on=True)))
    assert failed == {"tuya:1": SetFailure.OFFLINE}


def test_a_device_that_never_answers_is_unreachable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("felix_hub.application.home.SET_WITHIN", 0.01)
    view = registry(FakeLink(hangs=True)).of(Actor(node="kitchen"))
    failed = asyncio.run(view.set([CHANDELIER], DeviceState(on=False)))
    assert failed == {"tuya:1": SetFailure.UNREACHABLE}
