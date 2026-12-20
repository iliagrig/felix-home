import asyncio
import errno
import io
import json
import logging
import re
import sys
import webbrowser
from collections.abc import AsyncIterable, AsyncIterator, Callable, Collection, Sequence
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from pydantic import BaseModel, SecretStr

from felix_hub import bootstrap
from felix_hub.adapters.state_files import StateFiles
from felix_hub.application.access import Access, Invited
from felix_hub.application.home import Registry
from felix_hub.application.music import HubMusic
from felix_hub.application.setup import SetupRelay
from felix_hub.application.voice import Voice
from felix_runtime.state import HubKey, read_key, write_key
from felix_sdk import (
    Embedder,
    LanguageModel,
    Plugin,
    SpeechToText,
    TextToSpeech,
    Transcript,
    VoiceActivityDetector,
    secret,
)
from felix_sdk.testing import FakeLanguageModel, Step


class Letters:
    threshold = 0.9
    margin = 0.05

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        return [[float(len(text))] for text in texts]


def letters() -> Plugin:
    plugin = Plugin("letters")

    @plugin.provider
    def embedder() -> Embedder:
        return Letters()

    return plugin


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """No config file or .env of the user's leaks in."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    return tmp_path


def installed(monkeypatch: pytest.MonkeyPatch, *plugins: Plugin) -> None:
    monkeypatch.setattr(bootstrap, "load_plugins", lambda _: list(plugins))


@pytest.mark.usefixtures("home")
@pytest.mark.parametrize(("flags", "shown"), [([], False), (["--verbose"], True)])
def test_verbose_logs_debug_too(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    flags: list[str],
    shown: bool,
) -> None:
    def loading(_: object) -> list[Plugin]:
        logging.getLogger("felix_hub.test").debug("loading plugins")
        return [letters()]

    monkeypatch.setattr(bootstrap, "load_plugins", loading)
    assert bootstrap.main([*flags, "config", "check"]) == 0
    assert ("loading plugins\n" in capsys.readouterr().err) is shown


@pytest.mark.usefixtures("home")
def test_felix_says_why_it_cant_start(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    installed(monkeypatch, Plugin("clock"))
    assert bootstrap.main(["chat"]) == 1
    assert capsys.readouterr().err == (
        "felix: no embedder installed: install felix-embedding-fastembed\n"
    )


def test_felix_names_the_embedder_turned_off(
    home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    installed(monkeypatch, letters())
    (home / "hub.toml").write_text("[plugins.letters]\nenabled = false\n", encoding="utf-8")
    assert bootstrap.main(["--config", str(home / "hub.toml"), "chat"]) == 1
    assert capsys.readouterr().err == "felix: no embedder enabled: enable letters\n"


def test_config_check_names_the_file_and_each_problem(
    home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    installed(monkeypatch, letters())
    path = home / "felix" / "hub.toml"
    path.parent.mkdir()
    path.write_text('version = 2\n[hub]\nlanguage = "xx"\n', encoding="utf-8")
    assert bootstrap.main(["config", "check"]) == 1
    assert capsys.readouterr().err == (
        f"felix: {path}: version: this hub reads version 1, not 2\n"
        f"{path}: hub.language: no language pack for 'xx'; there are en, ru\n"
    )


@pytest.mark.usefixtures("home")
def test_config_check_passes_without_a_file(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    installed(monkeypatch, letters())
    assert bootstrap.main(["config", "check"]) == 0
    assert capsys.readouterr().out == "config: ok\n"


class WeatherConfig(BaseModel):
    api_key: SecretStr = secret("WEATHER_API_KEY")


@pytest.mark.usefixtures("home")
def test_felix_runs_without_a_plugin_whose_key_is_missing(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("WEATHER_API_KEY", raising=False)
    installed(monkeypatch, letters(), Plugin("weather", config=WeatherConfig))
    assert bootstrap.main(["config", "check"]) == 0
    assert capsys.readouterr() == (
        "config: ok\n",
        "felix: warning: weather is off: set WEATHER_API_KEY in the environment or .env\n",
    )


@pytest.mark.usefixtures("home")
def test_the_hub_needs_speech_providers(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    installed(monkeypatch, letters())
    assert bootstrap.main(["hub"]) == 1
    assert capsys.readouterr().err == (
        "felix: no speech to text installed: install felix-stt-gladia\n"
    )


def test_a_named_file_must_exist(home: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert bootstrap.main(["--config", str(home / "nope.toml"), "config", "check"]) == 1
    assert capsys.readouterr().err == f"felix: {home / 'nope.toml'}: no such file\n"


@pytest.mark.usefixtures("home")
def test_config_schema_prints_json_schema(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    installed(monkeypatch, letters())
    assert bootstrap.main(["config", "schema"]) == 0
    schema = json.loads(capsys.readouterr().out)
    assert schema["properties"]["plugins"]["properties"].keys() == {"letters"}


class Speech:
    """Speech to text and text to speech."""

    sample_rate = 16_000

    async def transcribe(self, _: AsyncIterable[bytes], __: Collection[str]) -> Transcript:
        return Transcript("", None)

    async def synthesize(self, text: str, _: str) -> AsyncIterator[bytes]:
        yield text.encode()


def speech() -> Plugin:
    plugin = Plugin("speech")

    @plugin.provider
    def stt() -> SpeechToText:
        return Speech()

    @plugin.provider
    def tts() -> TextToSpeech:
        return Speech()

    return plugin


class SpeechConfig(BaseModel):
    api_key: SecretStr = secret("SPEECH_API_KEY")


def started_by(started: list[str]) -> list[Plugin]:
    """An embedder, and speech that needs a key; each notes in `started` when it's created."""
    embedding, speaking = Plugin("letters"), Plugin("speech", config=SpeechConfig)

    @embedding.provider
    def embedder() -> Embedder:
        started.append("embedder")
        return Letters()

    @speaking.provider
    def stt(config: SpeechConfig) -> SpeechToText:  # noqa: ARG001 - settings it takes
        started.append("stt")
        return Speech()

    @speaking.provider
    def tts(config: SpeechConfig) -> TextToSpeech:  # noqa: ARG001 - settings it takes
        started.append("tts")
        return Speech()

    return [embedding, speaking]


@pytest.mark.usefixtures("home")
@pytest.mark.parametrize(
    ("key", "started"), [(None, ["embedder"]), ("secret", ["stt", "tts", "embedder"])]
)
def test_prepare_starts_what_the_hub_starts_and_needs_no_keys(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    key: str | None,
    started: list[str],
) -> None:
    if key:
        monkeypatch.setenv("SPEECH_API_KEY", key)
    else:
        monkeypatch.delenv("SPEECH_API_KEY", raising=False)
    got: list[str] = []
    installed(monkeypatch, *started_by(got))
    assert bootstrap.main(["prepare"]) == 0
    assert got == started
    assert capsys.readouterr() == ("felix: ready\n", "")


class Ears:
    def listen(self) -> Callable[[bytes], bool]:
        return any


def silero() -> Plugin:
    """Runs on the node."""
    plugin = Plugin("silero")

    @plugin.provider
    def ears() -> VoiceActivityDetector:
        return Ears()

    return plugin


def test_the_hub_leaves_the_nodes_plugins_to_the_node(
    home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    installed(monkeypatch, letters(), silero())
    assert bootstrap.main(["config", "check"]) == 0
    (home / "hub.toml").write_text("[plugins.silero]\n", encoding="utf-8")
    assert bootstrap.main(["--config", str(home / "hub.toml"), "config", "check"]) == 1
    assert capsys.readouterr().err == (
        f"felix: {home / 'hub.toml'}: plugins.silero: the hub doesn't run it\n"
    )


class NodeServer:
    """Stands in for the hub's server: notes where it listens and what nodes on this machine
    find, then the user presses Ctrl-C."""

    def __init__(self, state: Path, refused: OSError | None = None) -> None:
        self.local = state / "local-hub.json"
        self.refused = refused
        self.where: tuple[str, int] | None = None
        self.access: Access | None = None
        self.home: Registry | None = None
        self.setup: SetupRelay | None = None
        self.music: HubMusic | None = None
        self.found: HubKey | None = None

    def __call__(
        self, _: Voice, access: Access, home: Registry, setup: SetupRelay, music: HubMusic
    ) -> NodeServer:
        self.access, self.home, self.setup, self.music = access, home, setup, music
        return self

    @asynccontextmanager
    async def serving(self, host: str, port: int) -> AsyncIterator[str]:
        if self.refused:
            raise self.refused
        self.where = (host, port)
        asyncio.get_running_loop().call_soon(self.ctrl_c)
        yield f"ws://[{host}]:{port}" if ":" in host else f"ws://{host}:{port}"

    def ctrl_c(self) -> None:
        self.found = read_key(self.local)
        raise KeyboardInterrupt


def test_the_hub_listens_where_the_file_says(
    home: Path, state: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (home / "felix").mkdir()
    (home / "felix" / "hub.toml").write_text('[hub]\nlisten = "[::1]:9000"\n', "utf-8")
    server = NodeServer(state)
    monkeypatch.setattr(bootstrap, "NodeServer", server)
    installed(monkeypatch, letters(), speech())
    assert bootstrap.main(["hub"]) == 130
    assert server.where == ("::1", 9000)
    assert capsys.readouterr() == ("felix: nodes connect to ws://[::1]:9000\n", "")


@pytest.mark.parametrize(
    ("listen", "url"),
    [
        ("127.0.0.1:9000", "ws://127.0.0.1:9000"),
        ("0.0.0.0:9000", "ws://127.0.0.1:9000"),
        ("[::]:9000", "ws://[::1]:9000"),
    ],
)
def test_while_it_runs_nodes_on_its_machine_find_the_hub_and_its_token(
    home: Path, state: Path, monkeypatch: pytest.MonkeyPatch, listen: str, url: str
) -> None:
    (home / "felix").mkdir()
    (home / "felix" / "hub.toml").write_text(f'[hub]\nlisten = "{listen}"\n', "utf-8")
    server = NodeServer(state)
    monkeypatch.setattr(bootstrap, "NodeServer", server)
    installed(monkeypatch, letters(), speech())
    bootstrap.main(["hub"])
    assert server.access
    assert server.found == HubKey(url=url, token=server.access.local_token)
    assert not server.local.exists()


@pytest.mark.usefixtures("home")
def test_the_hub_says_why_it_cant_listen_and_leaves_the_running_hubs_file(
    state: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    running = HubKey(url="ws://127.0.0.1:8765", token="the running hub's")
    write_key(state / "local-hub.json", running)
    taken = OSError(errno.EADDRINUSE, "Address already in use")
    monkeypatch.setattr(bootstrap, "NodeServer", NodeServer(state, refused=taken))
    installed(monkeypatch, letters(), speech())
    assert bootstrap.main(["hub"]) == 1
    assert capsys.readouterr().err == (
        "felix: can't listen on 127.0.0.1:8765: Address already in use\n"
    )
    assert read_key(state / "local-hub.json") == running


def test_an_invite_names_where_nodes_reach_the_hub_and_a_fresh_code(
    home: Path, state: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (home / "felix").mkdir()
    (home / "felix" / "hub.toml").write_text('[hub]\nurl = "wss://felix.example.com"\n', "utf-8")
    installed(monkeypatch, letters())
    assert bootstrap.main(["invite"]) == 0
    out, err = capsys.readouterr()
    [first, join] = out.splitlines()
    assert first == "On the node, within 10 minutes:"
    assert re.fullmatch(r"  felix-node join wss://felix\.example\.com \w{4}-\w{4}", join)
    code = join.rpartition(" ")[2]
    assert isinstance(Access(StateFiles(state)).admit(code), Invited)
    assert err == ""


@pytest.mark.usefixtures("home")
def test_an_invite_says_why_it_cant_keep_the_code(
    state: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    state.parent.mkdir(parents=True, exist_ok=True)
    state.touch()
    installed(monkeypatch, letters())
    assert bootstrap.main(["invite"]) == 1
    assert capsys.readouterr().err == f"felix: {state}: File exists\n"


def test_nodes_lists_the_joined_ones_in_the_homes_time(
    home: Path, state: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (home / "felix").mkdir()
    (home / "felix" / "hub.toml").write_text('[hub]\ntimezone = "Asia/Tokyo"\n', "utf-8")
    installed(monkeypatch, letters())
    assert bootstrap.main(["nodes"]) == 0
    assert capsys.readouterr().out == "No node joined yet; felix invite adds one.\n"
    noon = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
    for name in ("kitchen", "hall"):
        access = Access(StateFiles(state), now=lambda: noon)
        invited = access.admit(access.invite())
        assert isinstance(invited, Invited)
        access.join(invited, name)
    assert bootstrap.main(["nodes"]) == 0
    assert capsys.readouterr().out == (
        "hall     joined 2026-12-14 21:00\nkitchen  joined 2026-12-14 21:00\n"
    )


@pytest.mark.usefixtures("home")
def test_nodes_remove_revokes_a_joined_node(
    state: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    access = Access(StateFiles(state))
    invited = access.admit(access.invite())
    assert isinstance(invited, Invited)
    token = access.join(invited, "kitchen")
    installed(monkeypatch, letters())
    assert bootstrap.main(["nodes", "remove", "kitchen"]) == 0
    assert access.admit(token) is None
    assert bootstrap.main(["nodes", "remove", "kitchen"]) == 1
    assert capsys.readouterr() == (
        "Removed kitchen: the hub drops it within 10 s.\n",
        "felix: no node joined as kitchen\n",
    )


def llm(*steps: Step) -> Plugin:
    plugin = Plugin("llm")

    @plugin.provider
    def model() -> LanguageModel:
        return FakeLanguageModel(list(steps))

    return plugin


@pytest.mark.usefixtures("home")
def test_chat_prints_the_agents_answer_to_what_the_fast_path_misses(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    installed(monkeypatch, letters(), llm(["Лев ", "Толстой."]))
    monkeypatch.setattr(sys, "stdin", io.StringIO("кто написал «Войну и мир»\n"))
    assert bootstrap.main(["chat"]) == 0
    assert capsys.readouterr().out == "Лев Толстой.\n"


@pytest.mark.usefixtures("home")
def test_without_a_timezone_the_home_is_in_the_systems_zone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model = FakeLanguageModel([["Феликс."]])
    plugin = Plugin("llm")

    @plugin.provider
    def provided() -> LanguageModel:
        return model

    installed(monkeypatch, letters(), plugin)
    monkeypatch.setattr(bootstrap, "system_zone", lambda: ZoneInfo("Asia/Tokyo"))
    monkeypatch.setattr(sys, "stdin", io.StringIO("как тебя зовут\n"))
    assert bootstrap.main(["chat"]) == 0
    [asked] = model.asked
    assert "Asia/Tokyo" in str(asked.messages[-1])


@pytest.mark.parametrize(
    ("hub", "link"),
    [
        ("", r"http://127\.0\.0\.1:8765/#pair=\w{4}-\w{4}"),
        ('url = "wss://felix.example.com"', r"https://felix\.example\.com/#pair=\w{4}-\w{4}"),
    ],
)
def test_dashboard_prints_a_link_that_pairs_a_browser_and_opens_one_on_this_machine(
    home: Path, state: Path, monkeypatch: pytest.MonkeyPatch, hub: str, link: str
) -> None:
    (home / "felix").mkdir()
    (home / "felix" / "hub.toml").write_text(f"[hub]\n{hub}\n", "utf-8")
    shown: list[str] = []
    monkeypatch.setattr(bootstrap, "_has_screen", lambda: True)
    monkeypatch.setattr(webbrowser, "open", shown.append)
    printed = io.StringIO()
    monkeypatch.setattr(sys, "stdout", printed)
    installed(monkeypatch, letters())
    assert bootstrap.main(["dashboard"]) == 0
    [first, printed_link] = printed.getvalue().splitlines()
    assert first == "Open within 10 minutes, in the browser that will manage Felix:"
    assert re.fullmatch(f"  {link}", printed_link)
    opened = not hub
    assert shown == ([printed_link.strip()] if opened else [])
    code = printed_link.rpartition("=")[2]
    browser, _ = Access(StateFiles(state)).pair(code, "Safari on macOS")
    assert browser == 1


def test_browsers_lists_the_paired_ones_in_the_homes_time_and_removes_one(
    home: Path, state: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (home / "felix").mkdir()
    (home / "felix" / "hub.toml").write_text('[hub]\ntimezone = "Asia/Tokyo"\n', "utf-8")
    installed(monkeypatch, letters())
    assert bootstrap.main(["browsers"]) == 0
    assert capsys.readouterr().out == "No browser paired yet; felix dashboard pairs one.\n"
    noon = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
    access = Access(StateFiles(state), now=lambda: noon)
    safari, token = access.pair(access.pairing_code(), "Safari on macOS")
    access.pair(access.pairing_code(), "Chrome on Android")
    access.seen(safari)
    assert bootstrap.main(["browsers"]) == 0
    assert bootstrap.main(["browsers", "remove", str(safari)]) == 0
    assert access.browser(token) is None
    assert bootstrap.main(["browsers", "remove", str(safari)]) == 1
    assert capsys.readouterr() == (
        "1  Safari on macOS    paired 2026-12-14 21:00, seen 2026-12-14 21:00\n"
        "2  Chrome on Android  paired 2026-12-14 21:00\n"
        "Removed browser 1: the hub drops it within 10 s.\n",
        "felix: no browser 1 is paired\n",
    )
