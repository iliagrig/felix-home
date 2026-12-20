import asyncio
import logging
import sys
from collections.abc import AsyncIterable, Callable, Sequence
from pathlib import Path
from types import ModuleType
from typing import NoReturn

import pytest
from pydantic import BaseModel

import felix_node.adapters
from felix_node import bootstrap
from felix_node.adapters.hub_link import HubRefusedError, JoinError
from felix_node.application.listening import Listener
from felix_node.application.talk import Outcome, Speaker
from felix_node.application.waking import Waker
from felix_protocol import Capability, Hello
from felix_runtime.state import HubKey, read_key, write_key
from felix_sdk import (
    Device,
    DeviceDriver,
    DeviceState,
    Plugin,
    SpeechToText,
    Transcript,
    VoiceActivityDetector,
    WakeWord,
    WakeWordDetector,
    Woke,
)


class Ears:
    def listen(self) -> Callable[[bytes], bool]:
        return any


class EarsConfig(BaseModel):
    threshold: float = 0.5


def silero() -> Plugin:
    plugin = Plugin("silero", config=EarsConfig)

    @plugin.provider
    def ears(config: EarsConfig) -> VoiceActivityDetector:  # noqa: ARG001 - settings it takes
        return Ears()

    return plugin


class Knock:
    word = WakeWord(spellings=("knock",), pre_roll=0.5)

    def listen(self) -> Callable[[bytes], Woke | None]:
        return lambda _: None


def livekit(fails: Exception | None = None) -> Plugin:
    plugin = Plugin("livekit")

    @plugin.provider
    def wakes() -> WakeWordDetector:
        if fails:
            raise fails
        return Knock()

    return plugin


class Stt:
    async def transcribe(self, audio: AsyncIterable[bytes], among: object) -> Transcript:
        raise NotImplementedError


def gladia() -> Plugin:
    plugin = Plugin("gladia")

    @plugin.provider
    def stt() -> SpeechToText:
        return Stt()

    return plugin


class Lamps:
    async def devices(self) -> list[Device]:
        return []

    async def set(self, device: str, state: DeviceState) -> None:
        raise NotImplementedError

    async def state(self, device: str) -> DeviceState:
        raise NotImplementedError


def lamps(fails: Exception | None = None) -> Plugin:
    plugin = Plugin("lamps")

    @plugin.provider
    def driver() -> DeviceDriver:
        if fails:
            raise fails
        return Lamps()

    return plugin


class Link:
    """Stands in for the link to the hub: notes what it was given, and how it ends."""

    def __init__(self, refused: str | None = None) -> None:
        self.refused = refused
        self.find: Callable[[], HubKey | None] = lambda: None
        self.hello: Hello | None = None
        self.joined = False
        self.speaker: object = None
        self.devices: object = None
        self.setup: object = None
        self.tried = asyncio.Event()

    def __call__(  # noqa: PLR0913 - as HubLink takes them
        self,
        find: Callable[[], HubKey | None],
        hello: Hello,
        *,
        joined: bool = False,
        speaker: object = None,
        devices: object = None,
        setup: object = None,
    ) -> Link:
        self.find, self.hello, self.joined, self.speaker = find, hello, joined, speaker
        self.devices, self.setup = devices, setup
        return self

    online = True

    async def quiet(self) -> bool:
        return False

    async def run(self) -> NoReturn:
        if self.refused:
            raise HubRefusedError(self.refused)
        self.tried.set()
        await asyncio.Event().wait()
        raise AssertionError

    async def turn(self, phrase: AsyncIterable[bytes], speaker: Speaker) -> Outcome:
        raise NotImplementedError


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """No config file or .env of the user's leaks in; no PortAudio needed."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    audio = ModuleType("audio")
    audio.Speaker = audio.Recording = object  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "felix_node.adapters.audio", audio)
    monkeypatch.setattr(felix_node.adapters, "audio", audio, raising=False)
    return tmp_path


def started(
    monkeypatch: pytest.MonkeyPatch,
    *plugins: Plugin,
    link: Link | None = None,
    flags: Sequence[str] = (),
    wakers: list[Waker | None] | None = None,
    sounded: list[bool] | None = None,
) -> tuple[int, Link, list[Listener]]:
    """Runs `felix-node` until the user presses Ctrl-D, at once; notes each talk's waker and
    whether it sounds, if asked."""
    link = link or Link()
    listeners: list[Listener] = []

    async def talk(
        _: object, listener: Listener, *__: object, waker: Waker | None, sounds: bool
    ) -> None:
        logging.getLogger("felix_node.test").debug("talking")
        listeners.append(listener)
        if wakers is not None:
            wakers.append(waker)
        if sounded is not None:
            sounded.append(sounds)

    monkeypatch.setattr(bootstrap, "load_plugins", lambda _: list(plugins))
    monkeypatch.setattr(bootstrap, "HubLink", link)
    monkeypatch.setattr(bootstrap, "talk", talk)
    return bootstrap.main(list(flags)), link, listeners


@pytest.mark.usefixtures("home")
@pytest.mark.parametrize(("flags", "shown"), [([], False), (["--verbose"], True)])
def test_verbose_logs_debug_too(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    flags: list[str],
    shown: bool,
) -> None:
    assert started(monkeypatch, silero(), flags=flags)[0] == 0
    assert ("talking\n" in capsys.readouterr().err) is shown


def test_the_node_says_hello_as_its_file_names_it_to_the_hub_on_its_machine(
    home: Path, state: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (home / "felix").mkdir()
    (home / "felix" / "node.toml").write_text(
        '[node]\nname = "kitchen"\n[voice]\npause = 0.8\nsounds = false\n'
        "[plugins.silero]\nthreshold = 0.7\n",
        "utf-8",
    )
    sounded: list[bool] = []
    code, link, [listener] = started(monkeypatch, silero(), gladia(), livekit(), sounded=sounded)
    assert sounded == [False]
    assert code == 0
    assert link.find() is None, "no hub runs on this machine yet"
    local = HubKey(url="ws://127.0.0.1:8765", token="local")
    write_key(state / "local-hub.json", local)
    assert link.find() == local
    assert not link.joined
    assert link.hello == Hello(node="kitchen", capabilities=bootstrap.AUDIO)
    assert listener.ends_on_pause
    assert capsys.readouterr().err == ""


def test_a_node_with_drivers_tells_the_hub_its_devices_and_room(
    home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (home / "felix").mkdir()
    (home / "felix" / "node.toml").write_text(
        '[node]\nname = "kitchen"\nroom = "Кухня"\n[plugins.lamps]\n', "utf-8"
    )
    code, link, _ = started(monkeypatch, silero(), gladia(), livekit(), lamps())
    assert code == 0
    assert link.hello == Hello(
        node="kitchen", capabilities=bootstrap.AUDIO | {Capability.DEVICES}, room="Кухня"
    )
    assert link.devices
    assert capsys.readouterr().err == ""


@pytest.mark.usefixtures("home")
def test_drivers_run_only_where_the_config_names_them(monkeypatch: pytest.MonkeyPatch) -> None:
    _, link, _ = started(monkeypatch, silero(), gladia(), livekit(), lamps())
    assert link.hello
    assert (link.hello.capabilities, link.hello.room, link.devices) == (bootstrap.AUDIO, None, None)


def test_a_driver_that_cant_start_is_off_with_a_warning(
    home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (home / "felix").mkdir()
    (home / "felix" / "node.toml").write_text("[plugins.lamps]\n", "utf-8")
    _, link, _ = started(
        monkeypatch, silero(), gladia(), livekit(), lamps(fails=RuntimeError("no LAN"))
    )
    assert not link.devices  # none runs, but one may start once set up
    assert link.hello is not None
    assert Capability.DEVICES in link.hello.capabilities
    assert capsys.readouterr().err == (
        "felix-node: warning: lamps is off: device driver lamps failed to start: no LAN\n"
    )


@pytest.mark.usefixtures("home")
def test_without_a_voice_activity_detector_enter_ends_a_phrase(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, _, [listener] = started(monkeypatch, gladia(), livekit())
    assert code == 0
    assert not listener.ends_on_pause
    assert capsys.readouterr().err == (
        "felix-node: warning: no voice activity detector installed: "
        "install felix-vad-silero; Enter ends a phrase\n"
    )


@pytest.mark.usefixtures("home")
def test_the_wake_word_starts_a_phrase_if_installed(monkeypatch: pytest.MonkeyPatch) -> None:
    wakers: list[Waker | None] = []
    started(monkeypatch, silero(), livekit(), wakers=wakers)
    [waker] = wakers
    assert waker is not None
    assert waker.word == "Knock"


def test_a_wake_word_turned_off_leaves_enter_without_a_warning(
    home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (home / "felix").mkdir()
    (home / "felix" / "node.toml").write_text("[plugins.livekit]\nenabled = false\n", "utf-8")
    wakers: list[Waker | None] = []
    started(monkeypatch, silero(), livekit(), wakers=wakers)
    assert wakers == [None]
    assert capsys.readouterr().err == ""


@pytest.mark.usefixtures("home")
@pytest.mark.parametrize(
    ("plugins", "why"),
    [
        ([], "no wake word detector installed: install felix-wakeword-livekit"),
        (
            [livekit(FileNotFoundError("no model 'felx'"))],
            "wake word detector livekit failed to start: no model 'felx'",
        ),
    ],
    ids=["not installed", "failing"],
)
def test_without_a_wake_word_enter_starts_a_phrase(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    plugins: list[Plugin],
    why: str,
) -> None:
    wakers: list[Waker | None] = []
    assert started(monkeypatch, silero(), *plugins, wakers=wakers)[0] == 0
    assert wakers == [None]
    assert capsys.readouterr().err == f"felix-node: warning: {why}; Enter starts a phrase\n"


def test_the_node_checks_its_file_and_names_the_hubs_plugins(
    home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    path = home / "felix" / "node.toml"
    path.parent.mkdir()
    path.write_text('[node]\nname = "Kitchen"\n[plugins.gladia]\n', "utf-8")
    code, _, _ = started(monkeypatch, silero(), gladia())
    assert code == 1
    assert capsys.readouterr().err == (
        f"felix-node: {path}: node.name: string should match pattern"
        " '^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$'\n"
        f"{path}: plugins.gladia: the node doesn't run it\n"
    )


@pytest.mark.usefixtures("home")
def test_a_hub_that_refuses_the_node_stops_it(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, _, listeners = started(monkeypatch, silero(), livekit(), link=Link(refused="name taken"))
    assert code == 1
    assert listeners == [], "the console never started"
    assert capsys.readouterr().err == "felix-node: name taken\n"


@pytest.mark.usefixtures("home")
def test_a_joined_hub_wins_over_the_one_on_this_machine(
    state: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    joined = HubKey(url="wss://felix.example.com", token="kitchen's")
    write_key(state / "joined-hub.json", joined)
    write_key(state / "local-hub.json", HubKey(url="ws://127.0.0.1:8765", token="local"))
    code, link, _ = started(monkeypatch, silero())
    assert code == 0
    assert link.find() == joined
    assert link.joined


def test_joining_keeps_the_hub_and_the_token_it_gave(
    home: Path, state: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (home / "felix").mkdir()
    (home / "felix" / "node.toml").write_text('[node]\nname = "kitchen"\n', "utf-8")
    asked: list[tuple[str, str, Hello]] = []

    async def join(url: str, code: str, hello: Hello) -> str:
        asked.append((url, code, hello))
        return "kitchen's"

    monkeypatch.setattr(bootstrap, "join", join)
    monkeypatch.setattr(bootstrap, "load_plugins", lambda _: [silero()])
    url = "wss://felix.example.com"
    assert bootstrap.main(["join", url, "7KQ2-M9XD"]) == 0
    assert asked == [(url, "7KQ2-M9XD", Hello(node="kitchen", capabilities=bootstrap.AUDIO))]
    assert read_key(state / "joined-hub.json") == HubKey(url=url, token="kitchen's")
    assert (state / "joined-hub.json").stat().st_mode & 0o777 == 0o600
    assert capsys.readouterr() == (f"felix-node: joined {url} as kitchen\n", "")


@pytest.mark.usefixtures("home")
def test_a_failed_join_says_why_and_keeps_nothing(
    state: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def join(*_: object) -> str:
        raise JoinError("the hub at wss://felix.example.com refused the code")

    monkeypatch.setattr(bootstrap, "join", join)
    monkeypatch.setattr(bootstrap, "load_plugins", lambda _: [silero()])
    assert bootstrap.main(["join", "wss://felix.example.com", "7KQ2-M9XD"]) == 1
    assert capsys.readouterr().err == (
        "felix-node: the hub at wss://felix.example.com refused the code\n"
    )
    assert not (state / "joined-hub.json").exists()


def test_leaving_forgets_the_joined_hub(state: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write_key(state / "joined-hub.json", HubKey(url="wss://felix.example.com", token="t"))
    assert bootstrap.main(["leave"]) == 0
    assert not (state / "joined-hub.json").exists()
    assert bootstrap.main(["leave"]) == 0
    assert capsys.readouterr().out == (
        "felix-node: left the joined hub\nfelix-node: this node joined no hub\n"
    )
