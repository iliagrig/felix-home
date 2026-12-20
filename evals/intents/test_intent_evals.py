"""No phrase may run the wrong command; hits are reported. See docs/architecture/intents.md."""

import asyncio
import tomllib
from datetime import date
from importlib.metadata import entry_points
from importlib.resources import files
from pathlib import Path
from typing import NamedTuple

import pytest
from pydantic import JsonValue

from felix_hub.adapters.dates import Dates
from felix_hub.adapters.device_targets import (
    BrightnessWords,
    DeviceTargets,
    OnOffWords,
    ShadeWords,
)
from felix_hub.adapters.durations import Durations
from felix_hub.adapters.expressions import Expressions
from felix_hub.adapters.music_words import SkipWords, VolumeWords
from felix_hub.adapters.plugins import start_embedder
from felix_hub.adapters.times import Times, TwelveHours
from felix_hub.adapters.weekdays import Weekdays
from felix_hub.adapters.zones import Zones
from felix_hub.application.arguments import Arguments
from felix_hub.application.config import load
from felix_hub.application.intents import SemanticMatcher
from felix_protocol import Device, DeviceKind
from felix_runtime.plugins import ENTRY_POINT_GROUP, load_plugins
from felix_sdk import Embedder

NONE = "none"
HERE = Path(__file__).parent
LANGUAGES = sorted(path.stem for path in HERE.glob("*.toml"))
TODAY = date(2026, 12, 17)
"""Dates in the eval files are read as on this Thursday."""
DEVICES = (
    Device(id="tuya:1", name="Люстра", room="Гостиная", kind=DeviceKind.LIGHT),
    Device(id="tuya:2", name="Лента", room="Гостиная", kind=DeviceKind.LIGHT),
    Device(id="tuya:3", name="Свет", room="Кухня", kind=DeviceKind.LIGHT),
    Device(id="tuya:4", name="Гирлянда", room="Гостиная", kind=DeviceKind.PLUG),
    Device(id="tuya:5", name="Чайник", room="Кухня", kind=DeviceKind.PLUG),
    Device(id="hue:1", name="Desk lamp", room="Office", kind=DeviceKind.LIGHT),
    Device(id="hue:2", name="Fan", room="Bedroom", kind=DeviceKind.PLUG),
)
"""The home device phrases in the eval files name."""


@pytest.fixture(scope="module")
def system() -> tuple[SemanticMatcher, Embedder, set[str]]:
    plugins = load_plugins(entry_points(group=ENTRY_POINT_GROUP))
    specs = [command.spec for plugin in plugins for command in plugin.commands.values()]
    defaults = load(plugins, {}, {}, languages={"en"})  # not the user's file
    embedder = start_embedder(plugins, defaults)
    words = files("felix_hub") / "language"
    times = Times(words)
    arguments = Arguments(
        {
            "duration": Durations(words),
            "date": Dates(words, today=lambda: TODAY, times=times),
            "time": times,
            "twelve_hour": TwelveHours(times),
            "weekdays": Weekdays(words),
            "zoneinfo": Zones(words),
            "arithmetic": Expressions(words),
            "device_target": DeviceTargets(words, lambda: DEVICES),
            "on_off": OnOffWords(words),
            "brightness": BrightnessWords(words),
            "shade": ShadeWords(words),
            "volume": VolumeWords(words),
            "skip": SkipWords(words),
        }
    )
    matcher = asyncio.run(SemanticMatcher.create(embedder, specs, arguments, languages=LANGUAGES))
    return matcher, embedder, {spec.name for spec in specs}


class Case(NamedTuple):
    phrase: str
    command: str
    args: JsonValue
    """None: not checked, as for a command that takes none."""


class Result(NamedTuple):
    case: Case
    command: str
    args: JsonValue
    score: float

    @property
    def wrong(self) -> bool:
        if self.command == NONE:
            return False
        wrong_args = self.case.args is not None and self.case.args != self.args
        return self.command != self.case.command or wrong_args


def cases_in(file: Path) -> list[Case]:
    """A command's phrases as a list, or as a table of phrases and their arguments."""
    cases = []
    for command, phrases in tomllib.loads(file.read_text("utf-8")).items():
        pairs = phrases.items() if isinstance(phrases, dict) else ((p, None) for p in phrases)
        cases += [Case(phrase, command, args) for phrase, args in pairs]
    return cases


@pytest.mark.parametrize("language", LANGUAGES)
def test_no_phrase_runs_the_wrong_command(
    language: str,
    system: tuple[SemanticMatcher, Embedder, set[str]],
    eval_report: list[str],
) -> None:
    matcher, embedder, installed = system
    cases = cases_in(HERE / f"{language}.toml")
    assert {case.command for case in cases} <= installed | {NONE}, "evals name nobody's commands"

    async def run() -> list[Result]:
        results = []
        for case in cases:
            intent = await matcher.match(case.phrase, language)
            [(_, score), *_] = await matcher.ranked(case.phrase, language)
            got = (intent.command, intent.args) if intent else (NONE, None)
            results.append(Result(case, *got, score))
        return results

    results = asyncio.run(run())
    expected = [r for r in results if r.case.command != NONE]
    misses = [r for r in expected if r.command == NONE]
    wrong = [r for r in results if r.wrong]
    hits = len(expected) - len(misses) - len(wrong)
    closest_none = max((r for r in results if r.case.command == NONE), key=lambda r: r.score)
    missed = [(r.case.phrase, round(r.score, 2)) for r in misses]
    eval_report.append(
        f"intents {language}: {hits} of {len(expected)} hit, {len(wrong)} wrong;"
        f" threshold {embedder.threshold}, closest none {closest_none.score:.2f}"
        f" {closest_none.case.phrase!r}, misses {missed}"
    )
    assert not wrong, f"case, got, its arguments, score: {wrong}"
