"""Words of a phrase, matched by their Snowball stems, so any case form says them: «люстру» is
«Люстра»; and levels said in them, of brightness or volume."""

import re
from collections.abc import Iterator, Sequence
from functools import cache
from typing import Any, Final, Literal, NamedTuple

import snowballstemmer  # type: ignore[import-untyped]
from number_parser import parse as digits
from pydantic import BaseModel

from felix_hub.adapters.durations import NUMBER_WORDS

_WORDS: Final = re.compile(r"[^\W\d_]+(?:[-'\u2019][^\W\d_]+)*")
_PERCENT: Final = re.compile(r"(\d+(?:[.,]\d+)?)\s*%")
_TOKENS: Final = re.compile(r"\d+(?:[.,]\d+)?|[^\W\d_]+")
ALGORITHMS: Final = {
    "da": "danish",
    "de": "german",
    "en": "english",
    "es": "spanish",
    "fi": "finnish",
    "fr": "french",
    "it": "italian",
    "nl": "dutch",
    "no": "norwegian",
    "pl": "polish",
    "pt": "portuguese",
    "ru": "russian",
    "sv": "swedish",
    "tr": "turkish",
    "uk": "ukrainian",
}
"""Snowball's stemmer for each language code; a language without one matches words as said."""

type LevelWord = Literal["full", "least", "up", "down"]


class Word(NamedTuple):
    said: str
    """Lowercase, «ё» without its dots."""
    stem: str
    start: int
    end: int


class Levels(BaseModel, extra="forbid", frozen=True):
    said: tuple[str, ...] = ()
    """Before a number: «яркость 30»."""
    percent: tuple[str, ...] = ()
    """After a number: «30 процентов»."""
    full: tuple[str, ...] = ()
    least: tuple[str, ...] = ()
    up: tuple[str, ...] = ()
    down: tuple[str, ...] = ()


def levels_said(text: str, levels: Levels, language: str) -> list[float | LevelWord]:
    """Percents, «30 процентов», «30%», as said; then words: «на полную», «ярче»."""
    if language in NUMBER_WORDS:
        text = digits(text, language=language) or text
    stems = [word.stem for word in split_words(text, language)]
    percents = [*_PERCENT.findall(text), *(n for n, _, _ in _percents(text, levels, language))]
    said: list[float | LevelWord] = [float(percent.replace(",", ".")) for percent in percents]
    named: tuple[tuple[LevelWord, tuple[str, ...]], ...] = (
        ("full", levels.full),
        ("least", levels.least),
        ("up", levels.up),
        ("down", levels.down),
    )
    for word, phrases in named:
        if any(has_phrase(stems, phrase_stems(phrase, language)) for phrase in phrases):
            said.append(word)
    return said


def level_spans(text: str, levels: Levels, language: str) -> list[tuple[int, int]]:
    """Percents in digits."""
    spans = {match.span(1) for match in _PERCENT.finditer(text)}
    spans |= {(start, end) for _, start, end in _percents(text, levels, language)}
    return sorted(spans)


def _percents(text: str, levels: Levels, language: str) -> Iterator[tuple[str, int, int]]:
    """Numbers before a percent word, «30 процентов»; or ending the phrase, just after the word
    for the level: «яркость на 30», not «яркость две трети»."""
    matches = list(_TOKENS.finditer(text))
    tokens = [match.group() for match in matches]
    percent = {stem(language, word) for word in levels.percent}
    said = {stem(language, word) for word in levels.said}
    for index, token in enumerate(tokens):
        if not token[0].isdigit():
            continue
        after = stem(language, tokens[index + 1]) if index + 1 < len(tokens) else ""
        before = {stem(language, word) for word in tokens[max(0, index - 2) : index]}
        if after in percent or (index == len(tokens) - 1 and said & before):
            yield token, *matches[index].span()


def split_words(text: str, language: str) -> list[Word]:
    return [
        Word(said, stem(language, said), match.start(), match.end())
        for match in _WORDS.finditer(text)
        if (said := plain(match.group()))
    ]


def said_words(text: str) -> list[str]:
    return [plain(word) for word in _WORDS.findall(text)]


def phrase_stems(phrase: str, language: str) -> tuple[str, ...]:
    return tuple(word.stem for word in split_words(phrase, language))


def has_phrase(stems: Sequence[str], phrase: Sequence[str]) -> bool:
    return bool(phrase) and any(True for _ in occurrences(stems, phrase))


def occurrences(words: Sequence[str], phrase: Sequence[str]) -> Iterator[int]:
    size = len(phrase)
    for first in range(len(words) - size + 1):
        if tuple(words[first : first + size]) == tuple(phrase):
            yield first


def stem(language: str, word: str) -> str:
    algorithm = ALGORITHMS.get(language)
    if algorithm is None:
        return plain(word)
    return str(_stemmer(algorithm).stemWord(plain(word)))


@cache
def _stemmer(algorithm: str) -> Any:
    return snowballstemmer.stemmer(algorithm)


def plain(word: str) -> str:
    return word.casefold().replace("ё", "е")  # noqa: RUF001 - Russian
