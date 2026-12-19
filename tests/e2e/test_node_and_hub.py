"""A hub and a node in one process: a phrase into the node's mic, the answer out of its speaker;
the devices the node's drivers reach."""

import asyncio
import io
import sys
import threading
from collections.abc import AsyncIterable, AsyncIterator, Callable, Collection, Iterator
from importlib.metadata import entry_points
from pathlib import Path

import pytest

from felix_hub.adapters.node_server import NodeServer
from felix_hub.adapters.state_files import StateFiles
from felix_hub.application.access import Access
from felix_hub.application.home import Registry
from felix_hub.application.voice import Voice
from felix_hub.bootstrap import build_assistant, read_config
from felix_node.adapters.console import talk
from felix_node.adapters.hub_link import HubLink, join
from felix_node.application.listening import Listener
from felix_node.application.waking import Waker
from felix_protocol import Actor, Capability, Hello
from felix_runtime.devices import Drivers
from felix_runtime.plugins import ENTRY_POINT_GROUP, load_plugins
from felix_runtime.state import HubKey, directory
from felix_sdk import Device, DeviceKind, DeviceState, Transcript, WakeWord, Woke

SAID = b"\x01\x00" * 1600


class Ears:
    """Hears the time asked for in any audio, and remembers it."""

    def __init__(self, heard: str = "what's the time now", language: str = "en") -> None:
        self.heard = heard
        self.language = language
        self.audio = b""

    async def transcribe(self, audio: AsyncIterable[bytes], among: Collection[str]) -> Transcript:  # noqa: ARG002 - the port's signature
        self.audio = b"".join([chunk async for chunk in audio])
        return Transcript(self.heard, self.language)


class Mouth:
    """Says a text as its UTF-8 bytes."""

    sample_rate = 16_000

    async def synthesize(self, text: str, language: str) -> AsyncIterator[bytes]:  # noqa: ARG002 - the port's signature
        yield text.encode()


class Speaker:
    def __init__(self) -> None:
        self.played: list[tuple[bytes, int]] = []
        self.heard = threading.Event()

    async def play(self, audio: AsyncIterable[bytes], sample_rate: int) -> None:
        self.played.append((b"".join([chunk async for chunk in audio]), sample_rate))
        self.heard.set()


class Recording:
    """The mic: `SAID`, then silence until Enter stops it."""

    def __init__(self) -> None:
        self.stopped = asyncio.Event()

    def stop(self) -> None:
        self.stopped.set()

    async def __aiter__(self) -> AsyncIterator[bytes]:
        yield SAID
        await self.stopped.wait()


def test_a_node_joins_by_invite_and_its_phrase_is_answered_aloud(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.chdir(tmp_path)  # no .env of the user's
    monkeypatch.setattr(sys, "stdin", io.StringIO("\n\n"))  # Enter, say it, Enter
    plugins = load_plugins(entry_points(group=ENTRY_POINT_GROUP))
    ears, speaker = Ears(), Speaker()

    async def hub_and_node() -> None:
        assistant, _ = await build_assistant(plugins, read_config(plugins, None))
        access = Access(StateFiles(directory()))
        voice = Voice(assistant, ears, Mouth())
        async with NodeServer(voice, access).serving("127.0.0.1", 0) as url:
            hello = Hello(node="kitchen", capabilities=frozenset(Capability))
            joined = HubKey(url=url, token=await join(url, access.invite(), hello))
            link = HubLink(lambda: joined, hello, joined=True)
            linking = asyncio.create_task(link.run())
            await link.tried.wait()
            await talk(link, Listener(None, pause=0.5), speaker, Recording)
            linking.cancel()

    asyncio.run(asyncio.wait_for(hub_and_node(), timeout=60))  # the first run downloads a model
    assert ears.audio == SAID
    [(answer, rate)] = speaker.played
    assert answer.decode().startswith("It's ")
    assert rate == Mouth.sample_rate
    out = capsys.readouterr().out
    assert out.startswith("kitchen joined\n")
    assert "kitchen connected\n" in out
    assert "kitchen > what's the time now\n" in out
    assert f"kitchen < {answer.decode()}" in out


KNOCK = b"\x55\x00" * 1600
"""0.1 s that completes the word."""
LOUD = b"\x7f\x00" * 1600
HUSH = b"\x01\x00" * 1600


class Knocks:
    word = WakeWord(spellings=("felix",), pre_roll=0.1)

    def listen(self) -> Callable[[bytes], Woke | None]:
        return lambda chunk: Woke(0.6, sure=False) if 0x55 in chunk else None


class Loudness:
    def listen(self) -> Callable[[bytes], bool]:
        return lambda chunk: max(chunk, default=0) >= 0x60


class OpenMic:
    """The first knocks, then speaks; every mic hushes until it's stopped.

    A reader takes up where the last left off, as from the real mic's queue.
    """

    opened = 0

    def __init__(self) -> None:
        OpenMic.opened += 1
        self.said = [KNOCK, LOUD] if OpenMic.opened == 1 else []
        self.stopped = False

    def stop(self) -> None:
        self.stopped = True

    async def __aiter__(self) -> AsyncIterator[bytes]:
        while self.said:
            yield self.said.pop(0)
        while not self.stopped:
            yield HUSH
            await asyncio.sleep(0.01)


class NoKeys:
    """Nobody touches the keyboard: Ctrl-D once the answer has played."""

    def __init__(self, speaker: Speaker) -> None:
        self.speaker = speaker

    def __iter__(self) -> Iterator[str]:
        self.speaker.heard.wait(timeout=30)
        return iter(())


def test_the_wake_word_starts_a_turn_and_the_name_doesnt_reach_the_assistant(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    plugins = load_plugins(entry_points(group=ENTRY_POINT_GROUP))
    ears, speaker = Ears("Felix, what's the time now"), Speaker()
    monkeypatch.setattr(sys, "stdin", NoKeys(speaker))

    async def hub_and_node() -> None:
        assistant, _ = await build_assistant(plugins, read_config(plugins, None))
        access = Access(StateFiles(directory()))
        voice = Voice(assistant, ears, Mouth())
        async with NodeServer(voice, access).serving("127.0.0.1", 0) as url:
            hello = Hello(node="kitchen", capabilities=frozenset(Capability))
            link = HubLink(lambda: HubKey(url=url, token=access.local_token), hello)
            linking = asyncio.create_task(link.run())
            await link.tried.wait()
            listener = Listener(Loudness(), pause=0.5)
            await talk(link, listener, speaker, OpenMic, Waker(Knocks()))
            linking.cancel()

    asyncio.run(asyncio.wait_for(hub_and_node(), timeout=60))
    assert ears.audio == KNOCK + LOUD + HUSH * 5
    [(answer, _)] = speaker.played
    out = capsys.readouterr().out
    assert "woke: 0.60\n" in out
    assert "kitchen > what's the time now\n" in out
    assert f"kitchen < {answer.decode()}" in out


class Lamps:
    """A driver on the node: the kitchen's light and the living room's."""

    def __init__(self) -> None:
        self.sets: list[tuple[str, DeviceState]] = []

    async def devices(self) -> list[Device]:
        return [
            Device(id="1", name="Свет", room="Кухня", kind=DeviceKind.LIGHT),
            Device(id="2", name="Люстра", room="Гостиная", kind=DeviceKind.LIGHT),
        ]

    async def set(self, device: str, state: DeviceState) -> None:
        self.sets.append((device, state))

    async def state(self, device: str) -> DeviceState:
        raise NotImplementedError


def test_a_node_switches_the_lights_its_drivers_reach_in_its_room(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "stdin", io.StringIO("\n\n"))
    plugins = load_plugins(entry_points(group=ENTRY_POINT_GROUP))
    lamps, speaker = Lamps(), Speaker()

    async def hub_and_node() -> str:
        home = Registry()
        assistant, _ = await build_assistant(plugins, read_config(plugins, None), home=home)
        access = Access(StateFiles(directory()))
        voice = Voice(assistant, Ears("выключи свет", "ru"), Mouth())
        server = NodeServer(voice, access, home)
        async with server.serving("127.0.0.1", 0) as url:
            hello = Hello(node="kitchen", capabilities=frozenset(Capability), room="Кухня")
            key = HubKey(url=url, token=access.local_token)
            link = HubLink(lambda: key, hello, devices=Drivers({"lamps": lamps}))
            linking = asyncio.create_task(link.run())
            await link.tried.wait()
            await talk(link, Listener(None, pause=0.5), speaker, Recording)
            linking.cancel()
            while server.connected:  # noqa: ASYNC110 - the server has no event for it
                await asyncio.sleep(0.01)
            later = await assistant.answer("включи люстру", actor=Actor(node="kitchen"))
            return await later.text()

    later = asyncio.run(asyncio.wait_for(hub_and_node(), timeout=60))
    assert lamps.sets == [("1", DeviceState(on=False))]
    assert speaker.played
    assert "kitchen > выключи свет\nkitchen < Выключил.\n" in capsys.readouterr().out
    assert later == "Устройства дома сейчас недоступны."
