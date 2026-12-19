"""Devices through the hub's own driver: a phrase in, a device set or read, the reply out."""

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass, field
from importlib.metadata import entry_points
from pathlib import Path

import pytest

from felix_hub.application.home import Registry
from felix_hub.bootstrap import build_assistant, drive, read_config
from felix_protocol import Actor
from felix_runtime.plugins import ENTRY_POINT_GROUP, load_plugins
from felix_sdk import Device, DeviceDriver, DeviceKind, DeviceState, DeviceUnreachableError, Plugin

HOME = (
    Device(id="1", name="Люстра", room="Гостиная", kind=DeviceKind.LIGHT),
    Device(id="2", name="Свет", room="Кухня", kind=DeviceKind.LIGHT),
    Device(id="3", name="Гирлянда", room="Гостиная", kind=DeviceKind.PLUG),
)
OFF = DeviceState(on=False)


@dataclass
class Driver:
    asleep: set[str] = field(default_factory=lambda: {"3"})
    sets: list[tuple[str, DeviceState]] = field(default_factory=list)

    async def devices(self) -> Sequence[Device]:
        return HOME

    async def set(self, device: str, state: DeviceState) -> None:
        if device in self.asleep:
            raise DeviceUnreachableError("no answer")
        self.sets.append((device, state))

    async def state(self, device: str) -> DeviceState:
        if device in self.asleep:
            raise DeviceUnreachableError("no answer")
        return next((state for set_, state in reversed(self.sets) if set_ == device), OFF)


def test_a_phrase_switches_and_reads_a_device_through_the_hubs_driver(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.chdir(tmp_path)  # no .env of the user's
    (tmp_path / "felix").mkdir()
    (tmp_path / "felix" / "hub.toml").write_text("[plugins.fake]\n")
    driver = Driver()
    fake = Plugin("fake")

    @fake.provider
    def start() -> DeviceDriver:
        return driver

    plugins = [*load_plugins(entry_points(group=ENTRY_POINT_GROUP)), fake]

    async def say(*phrases: str) -> list[str]:
        home = Registry()
        config = read_config(plugins, None)
        assistant, _ = await build_assistant(plugins, config, home=home)
        await drive(plugins, config, home)
        actor = Actor(node="cli")
        return [await (await assistant.answer(phrase, actor=actor)).text() for phrase in phrases]

    said = asyncio.run(
        say("выключи свет на кухне", "включи люстру", "включи гирлянду", "горит ли свет в гостиной")
    )
    assert said == ["Выключил.", "Включил.", "Гирлянда не отвечает.", "Да: Люстра."]
    assert driver.sets == [("2", DeviceState(on=False)), ("1", DeviceState(on=True))]
