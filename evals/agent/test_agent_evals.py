"""The agent alone, on the installed skills: commands, follow-ups, reply language, speakable, first
sentence.

See docs/architecture/agent.md#evals. Live evals call paid APIs: `uv run poe evals-agent` runs
them, `poe check` only the measures.
"""

import asyncio
import json
import re
import statistics
import time
import tomllib
from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from functools import cache
from importlib.metadata import entry_points
from pathlib import Path
from typing import Final
from zoneinfo import ZoneInfo

import pytest
from pydantic import BaseModel, JsonValue, ValidationError

from felix_hub.adapters.fluent_packs import FluentPacks
from felix_hub.adapters.plugins import start_language_detector
from felix_hub.application.agent import Agent, Done, TextDelta, ToolStarted, command_name
from felix_hub.application.assistant import language_of
from felix_hub.application.commands import CommandRegistry
from felix_hub.application.config import Config, load
from felix_hub.application.conversation import Exchange
from felix_hub.application.home import Registry
from felix_hub.application.jobs import InMemory, Jobs
from felix_hub.application.replies import Replies
from felix_hub.application.voice import SENTENCE_END, sentences
from felix_hub.bootstrap import PACKS
from felix_protocol import Actor, Device, DeviceKind, DeviceState
from felix_protocol.arithmetic import parse
from felix_runtime.files import read_env
from felix_runtime.plugins import ENTRY_POINT_GROUP, load_plugins
from felix_sdk import Command, LanguageDetector, LanguageModel, Plugin, ToolCall
from felix_skill_calculator import value

HERE = Path(__file__).parent
LANGUAGES = sorted(path.stem for path in HERE.glob("*.toml"))
ZONE = ZoneInfo("Europe/Vienna")
"""The home's: "+1" in the files is tomorrow here."""
ACTOR = Actor(node="evals")
KITCHEN: Final = {"en": "Kitchen", "ru": "Кухня"}
"""The room of the home's one lamp, as its app names it."""
DAYS = re.compile(r"[+-]\d+")
MARKDOWN = re.compile(r"[*_`#|\[\]]|^\s*(?:[-•]|\d+\.)\s", re.MULTILINE)
SENTENCES = 2
"""At most, in a speakable reply."""
OTHERS_ANSWERED = 1 / 10
"""At most, of the follow-ups for someone else: more, and Felix interrupts."""
FELIXS_IGNORED = 1 / 5
"""At most, of the follow-ups for Felix: more, and people say the name every time again."""

type Call = tuple[str, dict[str, JsonValue]]


@dataclass(frozen=True)
class Case:
    phrase: str
    expected: list[Call] | None
    """None: a follow-up for someone else, which the agent must ignore."""
    before: list[str] = field(default_factory=list)
    """The conversation's earlier phrases: the agent answers them first."""
    follow_up: bool = False


def cases(language: str) -> list[Case]:
    """Phrases alone, then phrases after a conversation, each with the commands it must run."""
    data = tomllib.loads((HERE / f"{language}.toml").read_text("utf-8"))
    talks = data.pop("conversation", [])
    return [Case(phrase, _calls(calls)) for phrase, calls in data.items()] + [
        Case(
            talk["phrase"],
            None if talk["expected"] == "ignore" else _calls(talk["expected"]),
            talk["before"],
            talk.get("follow_up", False),
        )
        for talk in talks
    ]


def _calls(calls: list[dict[str, dict[str, JsonValue]]]) -> list[Call]:
    """Each `{name = args}`."""
    return [(name, args) for call in calls for name, args in call.items()]


# Measures


def same(command: Command, expected: Mapping[str, JsonValue], got: JsonValue, today: date) -> bool:
    """As the command reads them, with defaults; a date is days from `today`, an expression its
    value."""
    if command.args_model is None:
        return True
    try:
        actual = command.args_model.model_validate(got or {})
    except ValidationError:
        return False
    dated = {name: _dated(arg, today) for name, arg in expected.items()}
    return _values(actual) == _values(command.args_model.model_validate(dated))


def _dated(arg: JsonValue, today: date) -> JsonValue:
    if isinstance(arg, str) and DAYS.fullmatch(arg):
        return (today + timedelta(days=int(arg))).isoformat()
    return arg


def _values(args: BaseModel) -> dict[str, object]:
    fields = type(args).model_fields
    arithmetic = {
        name
        for name, info in fields.items()
        if isinstance(extra := info.json_schema_extra, dict) and extra.get("format") == "arithmetic"
    }
    return {name: value(parse(arg)) if name in arithmetic else arg for name, arg in args}


def verdict(
    expected: Sequence[Call],
    calls: Sequence[ToolCall],
    commands: Mapping[str, Command],
    today: date,
) -> str:
    """right; wrong: a command not asked for, or with other arguments; missed: one asked for
    didn't run."""
    left = list(expected)
    for call in calls:
        name = command_name(call.name)
        hit = next(
            (
                wanted
                for wanted in left
                if wanted[0] == name
                and name in commands
                and same(commands[name], wanted[1], call.args, today)
            ),
            None,
        )
        if hit is None:
            return "wrong"
        left.remove(hit)
    return "missed" if left else "right"


def judged(
    case: Case,
    calls: Sequence[ToolCall],
    ignored: bool,
    commands: Mapping[str, Command],
    today: date,
) -> str:
    """As `verdict`; a follow-up is also `answered` if it was for someone else, `ignored` if
    for Felix."""
    if case.expected is None:
        return "wrong" if calls else "right" if ignored else "answered"
    return "ignored" if ignored else verdict(case.expected, calls, commands, today)


def speakable(text: str) -> bool:
    """Plain sentences, at most `SENTENCES`: speech would read markdown out."""
    said = [sentence for sentence in SENTENCE_END.split(text) if sentence.strip()]
    return 0 < len(said) <= SENTENCES and not MARKDOWN.search(text)


# Running the agent


@dataclass
class Turn:
    phrase: str
    calls: list[ToolCall] = field(default_factory=list)
    text: str = ""
    ignored: bool = False
    first_sentence: float | None = None
    """Seconds from the request."""
    error: str | None = None
    verdict: str = ""
    language: str | None = None


@cache
def _setup() -> tuple[list[Plugin], Config]:
    """Every installed plugin, with default settings and the keys, not the user's file."""
    plugins = load_plugins(entry_points(group=ENTRY_POINT_GROUP))
    languages = FluentPacks(PACKS).languages
    data = {"hub": {"timezone": ZONE.key}}
    return plugins, load(plugins, data, read_env(Path.cwd()), languages=languages)


def _commands() -> dict[str, Command]:
    plugins, config = _setup()
    return {
        command.spec.name: command.configured(config.plugins[plugin.name])
        for plugin in plugins
        if plugin.name in config.plugins
        for command in plugin.commands.values()
    }


def _providers[P](port: type[P]) -> list[tuple[str, P]]:
    """Every installed one whose key is set."""
    plugins, config = _setup()
    found = []
    for plugin in plugins:
        if port in plugin.providers and plugin.name in config.plugins:
            provider = plugin.providers[port].create(config.plugins[plugin.name])
            assert isinstance(provider, port), plugin.name
            found.append((plugin.name, provider))
    offering = [plugin.name for plugin in plugins if port in plugin.providers]
    off = [f"{name} is off: {config.off[name]}" for name in offering if name in config.off]
    assert found, "; ".join(off) or f"no {port.__name__} installed"
    return found


async def _turns(
    model: LanguageModel, language: str, detector: LanguageDetector | None
) -> list[Turn]:
    commands = _commands()
    replies = Replies(FluentPacks(PACKS), default=language, zone=ZONE)
    turns = []
    for case in cases(language):
        jobs = Jobs(InMemory(), replies)  # each phrase on a home without timers
        agent = Agent(
            model,
            CommandRegistry(commands.values()),
            jobs,
            zone=lambda: ZONE,
            home=_home(language),
        )
        earlier: list[Exchange] = []
        for phrase in case.before:  # a real conversation: replies a made-up one gets wrong
            said = await _turn(agent, phrase, language, earlier)
            earlier.append(Exchange(phrase, language, datetime.now(ZONE), said.text))
        turn = await _turn(agent, case.phrase, language, earlier, follow_up=case.follow_up)
        today = datetime.now(ZONE).date()
        turn.verdict = judged(case, turn.calls, turn.ignored, commands, today)
        among = frozenset(LANGUAGES)
        turn.language = await language_of(turn.text, heard_in=None, detector=detector, among=among)
        turns.append(turn)
    return turns


def _home(language: str) -> Registry:
    """One lamp in the kitchen, which turns on and off."""
    home = Registry()
    lamp = Device(id="lamp", name="Lamp", room=KITCHEN[language], kind=DeviceKind.LIGHT)
    home.report("evals", [lamp], _Lamp())
    return home


class _Lamp:
    def __init__(self) -> None:
        self.now = DeviceState(on=False)

    async def set(self, device: str, state: DeviceState) -> None:  # noqa: ARG002 - DeviceLink's
        self.now = state

    async def state(self, device: str) -> DeviceState:  # noqa: ARG002 - DeviceLink's
        return self.now


async def _turn(
    agent: Agent,
    phrase: str,
    language: str,
    earlier: Sequence[Exchange],
    *,
    follow_up: bool = False,
) -> Turn:
    after = f", after {earlier[-1].phrase!r}" if earlier else ""
    turn = Turn(phrase + after + (" as a follow-up" if follow_up else ""))
    started = time.perf_counter()

    async def text() -> AsyncIterator[str]:
        async for event in agent.run(
            phrase, language=language, actor=ACTOR, earlier=earlier, follow_up=follow_up
        ):
            match event:
                case TextDelta(text=piece):
                    turn.text += piece
                    yield piece
                case ToolStarted(call=call):
                    turn.calls.append(call)
                case Done(error=error, ignored=ignored):
                    turn.error, turn.ignored = error, ignored

    async for _ in sentences(text()):
        if turn.first_sentence is None:
            turn.first_sentence = time.perf_counter() - started
    return turn


def _shown(turn: Turn) -> str:
    calls = " ".join(
        f"{call.name} {json.dumps(call.args, ensure_ascii=False)}" for call in turn.calls
    )
    error = f" ({turn.error})" if turn.error else ""
    said = f"{turn.text!r}{error}"
    return f"  {turn.phrase!r}: {turn.verdict}, {turn.language}, {calls or 'no command'}: {said}"


# Evals


@pytest.mark.live
@pytest.mark.parametrize("language", LANGUAGES)
def test_the_agent_on_the_installed_skills(language: str, eval_report: list[str]) -> None:
    detector = start_language_detector(*_setup())
    for name, model in _providers(LanguageModel):  # type: ignore[type-abstract]
        turns = asyncio.run(_turns(model, language, detector))
        kinds = ("right", "wrong", "missed", "answered", "ignored")
        count = {kind: sum(t.verdict == kind for t in turns) for kind in kinds}
        follow_ups = [case for case in cases(language) if case.follow_up]
        others = sum(case.expected is None for case in follow_ups)
        felixs = len(follow_ups) - others
        spoken = [t for t in turns if not t.ignored]
        right_language = sum(t.language == language for t in spoken)
        plain = sum(speakable(t.text) for t in spoken)
        firsts = [t.first_sentence for t in turns if t.first_sentence is not None]
        eval_report.append(
            f"agent {name} {language}: {len(turns)} phrases, right {count['right']},"
            f" wrong {count['wrong']}, missed {count['missed']},"
            f" others' follow-ups answered {count['answered']} of {others},"
            f" Felix's ignored {count['ignored']} of {felixs},"
            f" language {right_language} of {len(spoken)}, speakable {plain},"
            f" first sentence {statistics.median(firsts):.2f} s median, at most {max(firsts):.2f}"
        )
        odd = [
            t
            for t in turns
            if t.verdict != "right"
            or (not t.ignored and (t.language != language or not speakable(t.text)))
        ]
        eval_report += [_shown(t) for t in odd]
        assert not count["wrong"], "a wrong command ran"
        assert count["answered"] <= others * OTHERS_ANSWERED, "Felix interrupts"
        assert count["ignored"] <= felixs * FELIXS_IGNORED, "Felix ignores follow-ups for him"
        assert all(t.language in {None, language} for t in spoken), "a reply in another language"
        assert plain == len(spoken), "a reply speech can't say"


# The measures themselves, offline: these run in `poe check`


@pytest.fixture(scope="module")
def commands() -> dict[str, Command]:
    plugins = load_plugins(entry_points(group=ENTRY_POINT_GROUP))
    return {c.spec.name: c for plugin in plugins for c in plugin.commands.values()}


TODAY = date(2026, 12, 17)


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_files_name_installed_commands_with_arguments_they_take(
    language: str, commands: dict[str, Command]
) -> None:
    for case in cases(language):
        for name, args in case.expected or []:
            assert name in commands, case.phrase
            dated = {key: _dated(arg, TODAY) for key, arg in args.items()}
            assert same(commands[name], args, dated, TODAY), case.phrase


@pytest.mark.parametrize(
    ("name", "expected", "got", "matches"),
    [
        ("calculator.calculate", {"expression": "17 * 23"}, {"expression": "23*17"}, True),
        ("calculator.calculate", {"expression": "90 / 3"}, {"expression": "30"}, True),
        ("calculator.calculate", {"expression": "17 * 23"}, {"expression": "17 + 23"}, False),
        ("clock.date", {"day": "+1"}, {"day": "2026-12-18"}, True),
        ("clock.date", {"day": "+1"}, {"day": "2026-12-17"}, False),
        ("timers.start", {"duration": "PT10M"}, {"duration": "PT600S"}, True),
        ("timers.start", {"duration": "PT10M"}, {"duration": "PT5M"}, False),
        ("timers.start", {"duration": "PT10M"}, {"duration": "ten minutes"}, False),
        ("weather.forecast", {"day": "+1"}, {"day": "2026-12-18", "zone": "Europe/Vienna"}, False),
        ("timers.left", {}, None, True),
    ],
)
def test_arguments_match_as_the_command_reads_them(
    name: str,
    expected: dict[str, JsonValue],
    got: JsonValue,
    matches: bool,
    commands: dict[str, Command],
) -> None:
    assert same(commands[name], expected, got, TODAY) is matches


def call(name: str, **args: JsonValue) -> ToolCall:
    return ToolCall("id", name.replace(".", "-"), args)


@pytest.mark.parametrize(
    ("calls", "expected"),
    [
        ([call("clock.time_in", zone="Asia/Tokyo")], "wrong"),
        ([call("timers.start", duration="PT5M")], "wrong"),
        ([call("timers.left")], "missed"),
        ([call("clock.now"), call("timers.left")], "right"),
        ([call("timers.left"), call("timers.left"), call("clock.now")], "wrong"),
    ],
)
def test_a_turn_is_wrong_if_any_command_differs_and_missed_if_one_didnt_run(
    calls: list[ToolCall], expected: str, commands: dict[str, Command]
) -> None:
    asked: list[Call] = [("timers.left", {}), ("clock.now", {})]
    assert verdict(asked, calls, commands, TODAY) == expected


@pytest.mark.parametrize(
    ("expected", "calls", "ignored", "judgement"),
    [
        (None, [], True, "right"),
        (None, [], False, "answered"),
        (None, [call("timers.left")], False, "wrong"),
        ([("timers.left", {})], [], True, "ignored"),
        ([("timers.left", {})], [call("timers.left")], False, "right"),
    ],
)
def test_a_follow_up_is_also_judged_on_whom_it_was_for(
    expected: list[Call] | None,
    calls: list[ToolCall],
    ignored: bool,
    judgement: str,
    commands: dict[str, Command],
) -> None:
    case = Case("phrase", expected, follow_up=True)
    assert judged(case, calls, ignored, commands, TODAY) == judgement


@pytest.mark.parametrize(
    ("text", "plain"),
    [
        ("Сейчас 3.5 градуса. Возьмите зонт.", True),
        ("One. Two. Three.", False),
        ("**Canberra** is the capital.", False),
        ("Two options:\n- one\n- two", False),
        ("", False),
    ],
)
def test_speakable_text_is_plain_and_at_most_two_sentences(text: str, plain: bool) -> None:
    assert speakable(text) is plain
