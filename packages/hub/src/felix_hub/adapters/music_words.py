"""Music in a phrase: «громче» → a step of 10, «громкость 30 процентов» → 30; «предыдущий трек»
→ -1. Words come from each language's word list, by their stems. See
docs/architecture/music.md#api."""

import tomllib
from importlib.resources.abc import Traversable
from typing import Final

from pydantic import BaseModel, JsonValue

from felix_hub.adapters.words import (
    Levels,
    has_phrase,
    level_spans,
    levels_said,
    phrase_stems,
    split_words,
)

FULL: Final = 100
STEP: Final = 10
"""Of «громче» and «тише»."""
LEAST: Final = STEP
"""«на минимум»: quiet, not silent."""


class _Music(BaseModel, extra="forbid", frozen=True):
    next: tuple[str, ...] = ()
    previous: tuple[str, ...] = ()
    volume: Levels = Levels()


class _WordList(BaseModel, frozen=True):
    music: _Music | None = None


def _word_lists(directory: Traversable) -> dict[str, _Music]:
    """`[music]` of each `<language>.toml` in `directory` that has one."""
    lists = {}
    for file in directory.iterdir():
        if file.name.endswith(".toml"):
            try:
                words = _WordList.model_validate(tomllib.loads(file.read_text("utf-8"))).music
            except ValueError as error:
                raise ValueError(f"{file.name}: {error}") from error
            if words is not None:
                lists[file.name.removesuffix(".toml")] = words
    return lists


class VolumeWords:
    """Reads a volume, `VolumeChange` as JSON: «30 процентов», «на полную», «на минимум» as
    a level; «громче», «тише» as a step. Two readings are for the agent."""

    def __init__(self, directory: Traversable) -> None:
        self._lists = {language: words.volume for language, words in _word_lists(directory).items()}

    def read(self, text: str, language: str) -> JsonValue | None:
        words = self._lists.get(language)
        if words is None:
            return None
        found: set[tuple[str, int]] = set()
        for said in levels_said(text, words, language):
            match said:
                case "full":
                    found.add(("level", FULL))
                case "least":
                    found.add(("level", LEAST))
                case "up":
                    found.add(("step", STEP))
                case "down":
                    found.add(("step", -STEP))
                case percent:
                    if not 0 <= percent <= FULL:
                        return None
                    found.add(("level", round(percent)))
        if len(found) != 1:
            return None
        [(name, value)] = found
        return {name: value}

    def where(self, text: str, language: str) -> list[tuple[int, int]]:
        """Levels in digits: the matcher hears them as X, so «громкость 30» fits 40 too."""
        if (words := self._lists.get(language)) is None:
            return []
        return level_spans(text, words, language)


class SkipWords:
    """Reads which way to skip: «дальше», «следующий трек» as 1; «предыдущий», «назад» as -1.
    Both are for the agent."""

    def __init__(self, directory: Traversable) -> None:
        self._phrases = {
            language: [
                *((phrase_stems(phrase, language), 1) for phrase in words.next),
                *((phrase_stems(phrase, language), -1) for phrase in words.previous),
            ]
            for language, words in _word_lists(directory).items()
        }

    def read(self, text: str, language: str) -> JsonValue | None:
        stems = [word.stem for word in split_words(text, language)]
        found = {by for phrase, by in self._phrases.get(language, []) if has_phrase(stems, phrase)}
        return found.pop() if len(found) == 1 else None
