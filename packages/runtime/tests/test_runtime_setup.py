import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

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
from felix_runtime.setup import LATE, REPLACED, SetupRunner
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


def runner(*plugins: Plugin, after: list[str] | None = None) -> SetupRunner:
    async def started(name: str) -> None:
        if after is not None:
            after.append(name)

    tables: dict[str, Any] = {"plugins": {plugin.name: {} for plugin in plugins}}
    return SetupRunner(plugins, config(plugins, tables), node="mac", after=started)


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
