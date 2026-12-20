import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence
from typing import Any
from urllib.parse import parse_qsl, urlsplit

import pytest
from pydantic import BaseModel

from felix_protocol import (
    SetupAnswer,
    SetupDone,
    SetupEnd,
    SetupFailed,
    SetupField,
    SetupForm,
    SetupInfo,
    Setups,
    SetupStart,
    SetupStep,
    SetupWait,
)
from felix_runtime.config import Config, load
from felix_runtime.setup import LATE, NOT_THIS_LOGIN, REPLACED, SetupRunner, callback_of
from felix_sdk import Plugin, Setup, SetupError

CODE = SetupField(name="code", label="User code")
ROOM = SetupField(name="room", label="Room", choices=("Кухня", "Гостиная"))
type Sent = SetupStep | SetupEnd


class Linking(BaseModel):
    region: str = "eu"


def tuya(*, scanned: Callable[[], Awaitable[str]] | None = None) -> Plugin:
    plugin = Plugin("tuya", config=Linking)

    async def at_once() -> str:
        return "session"

    @plugin.setup
    async def link(setup: Setup, config: Linking) -> SetupDone:
        answer = await setup.form(CODE, ROOM)
        if answer["code"] == "bad":
            raise SetupError("Tuya refused the user code")
        if answer["code"] == "crash":
            raise KeyError("result")
        session = await setup.wait("Scan this", (scanned or at_once)(), qr="qr", within=0.05)
        return SetupDone(text=f"{session} in {config.region}, {answer['room']}")

    @plugin.setup_status
    def status() -> str | None:
        return "9 devices"

    return plugin


def config(plugins: Sequence[Plugin], data: dict[str, Any]) -> Config:
    class Tables(BaseModel):
        pass

    return load(plugins, data, {}, role="node", tables=Tables)[1]


def runner(
    *plugins: Plugin, after: list[str] | None = None, redirect_uri: str | None = None
) -> SetupRunner:
    async def started(name: str) -> None:
        if after is not None:
            after.append(name)

    tables: dict[str, Any] = {"plugins": {plugin.name: {} for plugin in plugins}}
    back = None if redirect_uri is None else (lambda: redirect_uri)
    return SetupRunner(
        plugins, config(plugins, tables), node="mac", after=started, redirect_uri=back
    )


class Interface:
    """What an admin sees of one flow; answers each form from `answers`."""

    def __init__(self, runner: SetupRunner, flow: str, *answers: dict[str, str]) -> None:
        self.runner = runner
        self.flow = flow
        self.answers = list(answers)
        self.sent: list[Sent] = []
        self.ended = asyncio.Event()
        self.shown = asyncio.Event()

    async def send(self, message: Sent) -> None:
        self.sent.append(message)
        self.shown.set()
        if isinstance(message, SetupEnd):
            self.ended.set()
        elif isinstance(message.step, SetupForm) and self.answers:
            answer = SetupAnswer(flow=self.flow, values=self.answers.pop(0))
            asyncio.get_running_loop().call_soon(self.runner.answer, answer)

    @property
    def steps(self) -> list[object]:
        return [message.step for message in self.sent]


def run[T](test: Callable[[], Awaitable[T]]) -> T:
    return asyncio.run(asyncio.wait_for(test(), timeout=5))


async def through(runner: SetupRunner, plugin: str, *answers: dict[str, str]) -> Interface:
    interface = Interface(runner, "f1", *answers)
    runner.start(SetupStart(flow="f1", plugin=plugin), interface.send)
    await interface.ended.wait()
    await asyncio.sleep(0)  # what runs after it
    return interface


def test_a_role_lists_the_flows_its_config_enables() -> None:
    plugins = [tuya(), Plugin("clock")]
    listed = SetupRunner(plugins, config(plugins, {"plugins": {"tuya": {}}}), node="mac")
    assert listed.setups() == Setups(
        setups=(SetupInfo(plugin="tuya", node="mac", status="9 devices"),)
    )
    assert not SetupRunner(plugins, config(plugins, {"plugins": {"tuya": {"enabled": False}}}))


def test_a_status_that_crashes_lists_as_not_set_up(caplog: pytest.LogCaptureFixture) -> None:
    plugin = tuya()

    @plugin.setup_status
    def broken() -> str | None:
        raise OSError("unreadable")

    assert runner(plugin).setups().setups[0].status is None
    assert "tuya: its status failed" in caplog.text


def test_a_flow_shows_its_steps_takes_answers_and_ends_done() -> None:
    after: list[str] = []
    answers = {"code": " ab12cd ", "room": "Кухня"}
    interface = run(lambda: through(runner(tuya(), after=after), "tuya", answers))
    assert interface.steps == [
        SetupForm(fields=(CODE, ROOM)),
        SetupWait(text="Scan this", qr="qr", within=0.05),
        SetupDone(text="session in eu, Кухня"),
    ]
    assert after == ["tuya"]


@pytest.mark.parametrize(
    ("answers", "why"),
    [
        ({"code": "bad", "room": "Кухня"}, "Tuya refused the user code"),
        ({"code": "crash", "room": "Кухня"}, "tuya failed: see mac's log"),
        ({"code": " ", "room": "Кухня"}, "No answer to «User code»"),
        ({"code": "ab12cd", "room": "Спальня"}, "«Спальня» isn't one of the choices for «Room»"),
    ],
    ids=["the plugin's sentence", "a crash", "an empty answer", "not a choice"],
)
def test_a_flow_that_fails_says_why_and_nothing_starts(answers: dict[str, str], why: str) -> None:
    after: list[str] = []
    interface = run(lambda: through(runner(tuya(), after=after), "tuya", answers))
    assert interface.steps[-1] == SetupFailed(text=why)
    assert after == []


def test_a_wait_past_its_time_fails_the_flow() -> None:
    async def never() -> str:
        await asyncio.Event().wait()
        return "session"

    answers = {"code": "ab12cd", "room": "Кухня"}
    interface = run(lambda: through(runner(tuya(scanned=never)), "tuya", answers))
    assert interface.steps[-1] == SetupFailed(text=LATE)


def test_a_timeout_inside_the_plugin_is_a_crash(caplog: pytest.LogCaptureFixture) -> None:
    async def times_out() -> str:
        raise TimeoutError

    answers = {"code": "ab12cd", "room": "Кухня"}
    interface = run(lambda: through(runner(tuya(scanned=times_out)), "tuya", answers))
    assert interface.steps[-1] == SetupFailed(text="tuya failed: see mac's log")
    assert "tuya crashed" in caplog.text


def test_a_plugin_the_role_cant_set_up_fails_at_once() -> None:
    interface = run(lambda: through(runner(tuya()), "spotify"))
    assert interface.steps == [SetupFailed(text="Nothing to set up for spotify on mac")]


async def waiting(runner: SetupRunner, flow: str) -> Interface:
    """Started, and showing its form."""
    interface = Interface(runner, flow)
    runner.start(SetupStart(flow=flow, plugin="tuya"), interface.send)
    await interface.shown.wait()
    return interface


def test_a_cancelled_flow_stops_without_an_end() -> None:
    async def cancel() -> Interface:
        setup = runner(tuya())
        interface = await waiting(setup, "f1")
        setup.cancel("f1")
        await asyncio.sleep(0.01)
        setup.answer(SetupAnswer(flow="f1", values={"code": "ab12cd", "room": "Кухня"}))
        await asyncio.sleep(0.01)
        return interface

    assert run(cancel).steps == [SetupForm(fields=(CODE, ROOM))]


def test_a_second_start_replaces_the_first() -> None:
    async def twice() -> tuple[Interface, Interface]:
        setup = runner(tuya())
        first = await waiting(setup, "f1")
        second = await waiting(setup, "f2")
        await first.ended.wait()
        return first, second

    first, second = run(twice)
    assert first.steps == [SetupForm(fields=(CODE, ROOM)), SetupFailed(text=REPLACED)]
    assert second.steps == [SetupForm(fields=(CODE, ROOM))]


def test_a_dropped_link_cancels_every_flow() -> None:
    async def dropped() -> Interface:
        setup = runner(tuya())
        interface = await waiting(setup, "f1")
        setup.cancel_all()
        await asyncio.sleep(0.01)
        return interface

    assert run(dropped).steps == [SetupForm(fields=(CODE, ROOM))]


def test_a_stray_answer_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    runner(tuya()).answer(SetupAnswer(flow="f9", values={}))
    assert "flow f9, which isn't running" in caplog.text


CALLBACK = "http://127.0.0.1:8765/setup/callback"


def spotify() -> Plugin:
    plugin = Plugin("spotify")

    @plugin.setup
    async def link(setup: Setup) -> SetupDone:
        authorize = (
            f"https://accounts.example/authorize?client_id=c&redirect_uri={setup.redirect_uri}"
        )
        query = await setup.login(authorize, text="Log in to Spotify", within=0.05)
        return SetupDone(text=" ".join(f"{name}={value}" for name, value in sorted(query.items())))

    return plugin


class Browser(Interface):
    """Logs in on each login step: comes back with what `back` makes of its `state`."""

    def __init__(self, runner: SetupRunner, back: Callable[[str], dict[str, str]] | None) -> None:
        super().__init__(runner, "f1")
        self.back = back

    async def send(self, message: Sent) -> None:
        await super().send(message)
        match message:
            case SetupStep(step=SetupWait(login=True, link=str(link))) if self.back:
                state = dict(parse_qsl(urlsplit(link).query))["state"]
                answer = SetupAnswer(flow=self.flow, values=self.back(state))
                asyncio.get_running_loop().call_soon(self.runner.answer, answer)


async def logged_in(runner: SetupRunner, back: Callable[[str], dict[str, str]] | None) -> Browser:
    browser = Browser(runner, back)
    runner.start(SetupStart(flow="f1", plugin="spotify"), browser.send)
    await browser.ended.wait()
    return browser


def test_a_login_adds_its_state_and_gets_the_query_the_browser_came_back_with() -> None:
    browser = run(lambda: logged_in(runner(spotify(), redirect_uri=CALLBACK), came_back))
    [step, end] = browser.steps
    assert isinstance(step, SetupWait)
    assert (step.text, step.login, step.within) == ("Log in to Spotify", True, 0.05)
    query = dict(parse_qsl(urlsplit(step.link or "").query))
    assert query.keys() == {"client_id", "redirect_uri", "state"}
    assert query["redirect_uri"] == CALLBACK
    assert len(query["state"]) >= 20
    assert end == SetupDone(text="code=c0de")


def came_back(state: str) -> dict[str, str]:
    return {"code": "c0de", "state": state}


def test_a_pasted_address_is_read_as_the_browsers_query() -> None:
    def pasted(state: str) -> dict[str, str]:
        return {"address": f" {CALLBACK}?code=c0de&state={state} "}

    browser = run(lambda: logged_in(runner(spotify(), redirect_uri=CALLBACK), pasted))
    assert browser.steps[-1] == SetupDone(text="code=c0de")


@pytest.mark.parametrize(
    "back",
    [
        lambda _: {"address": f"{CALLBACK}?code=c0de&state=another"},
        lambda _: {"address": "Ünïcode"},
        lambda _: {"code": "c0de"},
    ],
    ids=["another login's", "no address", "no state"],
)
def test_an_address_from_another_login_fails_the_flow(
    back: Callable[[str], dict[str, str]],
) -> None:
    browser = run(lambda: logged_in(runner(spotify(), redirect_uri=CALLBACK), back))
    assert browser.steps[-1] == SetupFailed(text=NOT_THIS_LOGIN)


def test_a_login_past_its_time_fails_the_flow() -> None:
    browser = run(lambda: logged_in(runner(spotify(), redirect_uri=CALLBACK), None))
    assert browser.steps[-1] == SetupFailed(text=LATE)


def test_a_login_fails_where_nothing_can_come_back() -> None:
    browser = run(lambda: logged_in(runner(spotify()), came_back))
    assert browser.steps == [SetupFailed(text="A login can't come back to mac")]


@pytest.mark.parametrize(
    ("hub", "callback"),
    [
        ("wss://felix.example.com", "https://felix.example.com/setup/callback"),
        ("wss://felix.example.com/felix", "https://felix.example.com/setup/callback"),
        ("ws://127.0.0.1:8765", "http://127.0.0.1:8765/setup/callback"),
    ],
)
def test_a_login_comes_back_through_the_hubs_address(hub: str, callback: str) -> None:
    assert callback_of(hub) == callback
