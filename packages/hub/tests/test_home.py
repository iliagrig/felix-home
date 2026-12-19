import asyncio
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from felix_hub.adapters.device_file import DEVICES, DeviceFile
from felix_hub.application.home import HUB, Registry
from felix_protocol import Actor, Device, DeviceKind, DeviceState, Target
from felix_runtime.state import StateError
from felix_sdk import DeviceFailure, DeviceUnreachableError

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

    async def state(self, device: str) -> DeviceState:
        if self.hangs:
            await asyncio.Event().wait()
        if device in self.unreachable:
            raise DeviceUnreachableError("no answer")
        return DeviceState(on=device == CHANDELIER.id)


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
    assert failed == {"tuya:2": DeviceFailure.UNREACHABLE}
    assert link.sets == [("tuya:1", DeviceState(on=True))]


def test_a_device_nobody_reaches_now_is_offline() -> None:
    home = Registry()
    view = home.of(Actor(node="kitchen"))
    failed = asyncio.run(view.set([CHANDELIER], DeviceState(on=True)))
    assert failed == {"tuya:1": DeviceFailure.OFFLINE}


def test_a_device_that_never_answers_is_unreachable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("felix_hub.application.home.SET_WITHIN", 0.01)
    view = registry(FakeLink(hangs=True)).of(Actor(node="kitchen"))
    failed = asyncio.run(view.set([CHANDELIER], DeviceState(on=False)))
    assert failed == {"tuya:1": DeviceFailure.UNREACHABLE}


def test_devices_are_read_through_their_owners_link_at_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("felix_hub.application.home.READ_WITHIN", 0.01)
    home = registry(FakeLink(unreachable={"tuya:2"}))
    home.report("mac", [GARLAND], FakeLink(hangs=True))
    home.report("pi", [KITCHEN], pi := FakeLink())
    home.gone("pi", pi)
    view = home.of(Actor(node="kitchen"))
    assert asyncio.run(view.states([CHANDELIER, STRIP, GARLAND, KITCHEN])) == {
        "tuya:1": DeviceState(on=True),
        "tuya:2": DeviceFailure.UNREACHABLE,
        "tuya:5": DeviceFailure.UNREACHABLE,
        "tuya:3": DeviceFailure.OFFLINE,
    }


def test_a_link_gone_leaves_its_devices_known_but_offline() -> None:
    home, link = Registry(), FakeLink()
    home.report("mac", [GARLAND], link)
    home.gone("mac", FakeLink())  # an older connection's end
    view = home.of(Actor(node="mac"))
    assert asyncio.run(view.set([GARLAND], DeviceState(on=True))) == {}
    home.gone("mac", link)
    assert asyncio.run(view.set([GARLAND], DeviceState(on=True))) == {
        "tuya:5": DeviceFailure.OFFLINE
    }
    assert home.devices == [GARLAND]


def test_devices_outlive_a_restart_in_a_file_only_the_hubs_user_reads(tmp_path: Path) -> None:
    Registry(DeviceFile(tmp_path / DEVICES)).report("mac", [GARLAND, STRIP], FakeLink())
    restarted = Registry(DeviceFile(tmp_path / DEVICES))
    assert restarted.devices == [GARLAND, STRIP]
    assert asyncio.run(restarted.of(Actor(node="mac")).set([GARLAND], DeviceState(on=True))) == {
        "tuya:5": DeviceFailure.OFFLINE
    }
    assert (tmp_path / DEVICES).stat().st_mode & 0o777 == 0o600


def test_devices_it_cant_keep_still_work(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    tmp_path.chmod(0o500)
    home = Registry(DeviceFile(tmp_path / DEVICES))
    with caplog.at_level(logging.ERROR):
        home.report("mac", [GARLAND], FakeLink())
    tmp_path.chmod(0o700)
    assert home.devices == [GARLAND]
    assert "can't keep the devices" in caplog.text


@pytest.mark.parametrize(
    ("content", "why"),
    [
        ('{"mac": [{"id": "lamp"}]}', "mac: 0: name: field required"),
        (None, "Not a directory"),
    ],
)
def test_an_unreadable_devices_file_is_named(tmp_path: Path, content: str | None, why: str) -> None:
    path = tmp_path / DEVICES
    if content is None:
        path = tmp_path / "file" / DEVICES
        (tmp_path / "file").touch()
    else:
        path.write_text(content)
    with pytest.raises(StateError, match=f"^{re.escape(f'{path}: {why}')}$"):
        Registry(DeviceFile(path))
