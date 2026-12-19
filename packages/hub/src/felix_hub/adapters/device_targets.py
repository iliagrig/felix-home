"""Devices in a phrase: «выключи свет на кухне» → off, lights in «Кухня»; «сделай синим» → hue
240. See docs/architecture/intents.md#arguments.

Names and rooms are the home's devices', matched by their Snowball stems, so any case form says
them: «люстру» is «Люстра». Kinds, «включи», «выключи», brightness and colour words come from each
language's word list, colours by their stems too: «синий» is «синим».
"""

import re
import tomllib
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from functools import cache
from importlib.resources.abc import Traversable
from typing import Any, Final, Literal, NamedTuple

import snowballstemmer  # type: ignore[import-untyped]
from number_parser import parse as digits
from pydantic import BaseModel, JsonValue

from felix_hub.adapters.durations import NUMBER_WORDS
from felix_protocol import Device, DeviceKind

_WORDS: Final = re.compile(r"[^\W\d_]+(?:[-'\u2019][^\W\d_]+)*")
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


HUES: Final = {
    "red": 0,
    "orange": 30,
    "yellow": 60,
    "green": 120,
    "cyan": 190,
    "blue": 240,
    "purple": 280,
    "pink": 320,
}
"""Each colour of the word lists, in degrees."""
WHITES: Final = {"warm": 0.0, "neutral": 0.5, "cold": 1.0}
"""Each white of the word lists, from warm to cold."""
STEP: Final = 0.25
"""Of «ярче» and «темнее»."""
_PERCENT: Final = re.compile(r"(\d+(?:[.,]\d+)?)\s*%")
_TOKENS: Final = re.compile(r"\d+(?:[.,]\d+)?|[^\W\d_]+")

type _Colour = Literal["red", "orange", "yellow", "green", "cyan", "blue", "purple", "pink"]
type _White = Literal["warm", "neutral", "cold"]
type _Shade = tuple[str, str]
"""`colour` or `white`, and which."""


class _Brightness(BaseModel, extra="forbid", frozen=True):
    said: tuple[str, ...] = ()
    """Before a number: «яркость 30»."""
    percent: tuple[str, ...] = ()
    """After a number: «30 процентов»."""
    full: tuple[str, ...] = ()
    least: tuple[str, ...] = ()
    up: tuple[str, ...] = ()
    down: tuple[str, ...] = ()


class _Devices(BaseModel, extra="forbid", frozen=True):
    on: tuple[str, ...] = ()
    off: tuple[str, ...] = ()
    kinds: dict[DeviceKind, tuple[str, ...]] = {}
    places: tuple[str, ...] = ()
    """Words before a room: «на кухне», "in the kitchen"."""
    brightness: _Brightness = _Brightness()
    colours: dict[_Colour, tuple[str, ...]] = {}
    whites: dict[_White, tuple[str, ...]] = {}


class _WordList(BaseModel, frozen=True):
    devices: _Devices | None = None


class _Word(NamedTuple):
    said: str
    """Lowercase, «ё» without its dots."""
    stem: str
    start: int
    end: int


@dataclass(frozen=True)
class _Found:
    first: int
    """Of the phrase's words: `words[first:last]`."""
    last: int
    name: str
    """As the device's app has it."""
    room: bool
    """A room's name, not a device's."""


def _word_lists(directory: Traversable) -> dict[str, _Devices]:
    """`[devices]` of each `<language>.toml` in `directory` that has one."""
    lists = {}
    for file in directory.iterdir():
        if file.name.endswith(".toml"):
            try:
                words = _WordList.model_validate(tomllib.loads(file.read_text("utf-8"))).devices
            except ValueError as error:
                raise ValueError(f"{file.name}: {error}") from error
            if words is not None:
                lists[file.name.removesuffix(".toml")] = words
    return lists


class DeviceTargets:
    """Reads a device target, `Target` as JSON: a device by its name, else one kind; a room, if
    named. Several devices, kinds or rooms are for the agent."""

    def __init__(self, directory: Traversable, devices: Callable[[], Sequence[Device]]) -> None:
        self._devices = devices
        lists = _word_lists(directory)
        self._kinds = {
            language: {
                _stem(language, word): kind for kind, words in words.kinds.items() for word in words
            }
            for language, words in lists.items()
        }
        self._places = {
            language: sorted((tuple(_said(place)) for place in words.places), key=len, reverse=True)
            for language, words in lists.items()
        }

    def read(self, text: str, language: str) -> JsonValue | None:
        words = _words(text, language)
        found = self._found(words, language)
        if self._elsewhere(words, found, language):
            return None
        devices = {name.name for name in found if not name.room}
        rooms = {name.name for name in found if name.room}
        named = {index for name in found for index in range(name.first, name.last)}
        kinds = {
            kind
            for index, word in enumerate(words)
            if index not in named and (kind := self._kinds.get(language, {}).get(word.stem))
        }
        if len(rooms) > 1:
            return None
        room: dict[str, JsonValue] = {"room": rooms.pop()} if rooms else {}
        if len(devices) == 1:
            return {"device": devices.pop(), **room}
        if not devices and len(kinds) == 1:
            return {"kind": str(kinds.pop()), **room}
        return None

    def _elsewhere(self, words: Sequence[_Word], found: Sequence[_Found], language: str) -> bool:
        """«на кухне» in a home without «Кухня»: the agent asks, rather than the node's room
        going dark."""
        starts = {name.first for name in found}
        said = [word.said for word in words]
        index = 0
        while index < len(said):
            place = next((p for p in self._places.get(language, []) if _at(said, index, p)), None)
            if place is None:
                index += 1
                continue
            index += len(place)
            if index not in starts:
                return True
        return False

    def where(self, text: str, language: str) -> list[tuple[int, int]]:
        """Names and rooms: the matcher hears them as X, so «включи X» fits any lamp."""
        words = _words(text, language)
        return [
            (words[name.first].start, words[name.last - 1].end)
            for name in self._found(words, language)
        ]

    def _found(self, words: Sequence[_Word], language: str) -> list[_Found]:
        """Names said, the longest first; none overlaps another."""
        stems = [word.stem for word in words]
        taken: set[int] = set()
        found = []
        for name, room in self._names(language):
            for first in _occurrences(stems, name[1]):
                last = first + len(name[1])
                if taken.isdisjoint(range(first, last)):
                    taken.update(range(first, last))
                    found.append(_Found(first, last, name[0], room))
        return sorted(found, key=lambda name: name.first)

    def _names(self, language: str) -> list[tuple[tuple[str, tuple[str, ...]], bool]]:
        """Each device's name and room with its stems, the longest first, devices before rooms."""
        devices = self._devices()
        names = {(device.name, False) for device in devices} | {
            (device.room, True) for device in devices if device.room
        }
        stemmed = [
            ((name, stems), room)
            for name, room in names
            # A lamp called «Свет» is one of the lights «свет» means, in any language's phrase.
            if (stems := tuple(word.stem for word in _words(name, language)))
            and (room or not self._kind_word(name))
        ]
        return sorted(stemmed, key=lambda name: (-len(name[0][1]), name[1]))

    def _kind_word(self, name: str) -> bool:
        return any(_stem(language, name) in kinds for language, kinds in self._kinds.items())


class OnOffWords:
    """Reads «включи» as true and «выключи» as false; "turn the lamp off" too: the words of a
    phrase in order, if not side by side."""

    def __init__(self, directory: Traversable) -> None:
        self._phrases = {
            language: [
                *((tuple(_said(phrase)), True) for phrase in lists.on),
                *((tuple(_said(phrase)), False) for phrase in lists.off),
            ]
            for language, lists in _word_lists(directory).items()
        }

    def read(self, text: str, language: str) -> JsonValue | None:
        said = _said(text)
        phrases = self._phrases.get(language, [])
        for together in (True, False):
            found = {on for phrase, on in phrases if _says(said, phrase, together=together)}
            if found:
                return found.pop() if len(found) == 1 else None
        return None


class BrightnessWords:
    """Reads a brightness, `BrightnessChange` as JSON: «30 процентов», «на полную», «на минимум» as
    a level; «ярче», «приглуши» as a step. Two readings are for the agent."""

    def __init__(self, directory: Traversable) -> None:
        self._lists = {
            language: words.brightness for language, words in _word_lists(directory).items()
        }

    def read(self, text: str, language: str) -> JsonValue | None:
        words = self._lists.get(language)
        if words is None:
            return None
        if language in NUMBER_WORDS:
            text = digits(text, language=language) or text
        stems = [word.stem for word in _words(text, language)]
        found: set[tuple[str, float]] = set()
        for percent in [
            *_PERCENT.findall(text),
            *(n for n, _, _ in _percents(text, words, language)),
        ]:
            level = float(percent.replace(",", ".")) / 100
            if not 0 < level <= 1:
                return None
            found.add(("level", max(level, 0.01)))
        for phrases, reading in [
            (words.full, ("level", 1.0)),
            (words.least, ("level", 0.01)),
            (words.up, ("step", STEP)),
            (words.down, ("step", -STEP)),
        ]:
            if any(_found(stems, _stems(phrase, language)) for phrase in phrases):
                found.add(reading)
        if len(found) != 1:
            return None
        [(name, value)] = found
        return {name: value}

    def where(self, text: str, language: str) -> list[tuple[int, int]]:
        """Levels in digits: the matcher hears them as X, so «30 процентов» fits 40 too."""
        if (words := self._lists.get(language)) is None:
            return []
        spans = {match.span(1) for match in _PERCENT.finditer(text)}
        spans |= {(start, end) for _, start, end in _percents(text, words, language)}
        return sorted(spans)


class ShadeWords:
    """Reads a shade, `Tone` as JSON: «синим» as a colour by its hue; «тёплый», «белый»,
    «холодный» as a white. «тёплый белый» is warm. Two shades are for the agent."""

    def __init__(self, directory: Traversable) -> None:
        lists = _word_lists(directory)
        self._phrases: dict[str, list[tuple[tuple[str, ...], _Shade]]] = {
            language: sorted(
                [
                    *(
                        (_stems(phrase, language), ("colour", colour))
                        for colour, phrases in words.colours.items()
                        for phrase in phrases
                    ),
                    *(
                        (_stems(phrase, language), ("white", white))
                        for white, phrases in words.whites.items()
                        for phrase in phrases
                    ),
                ],
                key=lambda phrase: -len(phrase[0]),
            )
            for language, words in lists.items()
        }
        self._blue = {
            language: blue[0]
            for language, words in lists.items()
            if (blue := words.colours.get("blue"))
        }

    def read(self, text: str, language: str) -> JsonValue | None:
        found = {shade for _, _, shade in self._found(_words(text, language), language)}
        if len(found) > 1 and ("white", "neutral") in found:
            found.discard(("white", "neutral"))  # «тёплый белый»
        if len(found) != 1:
            return None
        [(kind, name)] = found
        if kind == "colour":
            return {"colour": {"hue": HUES[name], "saturation": 1.0}}
        return {"white": WHITES[name]}

    def where(self, text: str, language: str) -> list[tuple[int, int]]:
        """Colours only: whites are weather words too, «холодно», "how cold is it"."""
        words = _words(text, language)
        found = self._found(words, language)
        return sorted(
            (words[first].start, words[last - 1].end)
            for first, last, (kind, _) in found
            if kind == "colour"
        )

    def heard_as(self, language: str) -> str:
        """Blue: the matcher hears «сделай X красным» as «сделай X синий», close to its examples
        in any colour, and far from «включи свет в X»."""
        return self._blue.get(language, "")

    def _found(self, words: Sequence[_Word], language: str) -> list[tuple[int, int, _Shade]]:
        """Shades said, the longest first; none overlaps another."""
        stems = [word.stem for word in words]
        taken: set[int] = set()
        found: list[tuple[int, int, _Shade]] = []
        for phrase, shade in self._phrases.get(language, []):
            for first in _occurrences(stems, phrase):
                if taken.isdisjoint(range(first, first + len(phrase))):
                    taken.update(range(first, first + len(phrase)))
                    found.append((first, first + len(phrase), shade))
        return found


def _percents(text: str, words: _Brightness, language: str) -> Iterator[tuple[str, int, int]]:
    """Numbers before a percent word, «30 процентов»; or ending the phrase, just after the word
    for brightness: «яркость на 30», not «яркость две трети»."""
    matches = list(_TOKENS.finditer(text))
    tokens = [match.group() for match in matches]
    percent = {_stem(language, word) for word in words.percent}
    said = {_stem(language, word) for word in words.said}
    for index, token in enumerate(tokens):
        if not token[0].isdigit():
            continue
        after = _stem(language, tokens[index + 1]) if index + 1 < len(tokens) else ""
        before = {_stem(language, word) for word in tokens[max(0, index - 2) : index]}
        if after in percent or (index == len(tokens) - 1 and said & before):
            yield token, *matches[index].span()


def _stems(phrase: str, language: str) -> tuple[str, ...]:
    return tuple(word.stem for word in _words(phrase, language))


def _found(stems: Sequence[str], phrase: Sequence[str]) -> bool:
    return bool(phrase) and any(True for _ in _occurrences(stems, phrase))


def _says(said: Sequence[str], phrase: Sequence[str], *, together: bool) -> bool:
    if together:
        return any(True for _ in _occurrences(said, phrase))
    words = iter(said)
    return all(word in words for word in phrase)


def _at(words: Sequence[str], index: int, phrase: Sequence[str]) -> bool:
    return tuple(words[index : index + len(phrase)]) == tuple(phrase)


def _occurrences(words: Sequence[str], phrase: Sequence[str]) -> Iterator[int]:
    size = len(phrase)
    for first in range(len(words) - size + 1):
        if tuple(words[first : first + size]) == tuple(phrase):
            yield first


def _words(text: str, language: str) -> list[_Word]:
    return [
        _Word(said, _stem(language, said), match.start(), match.end())
        for match in _WORDS.finditer(text)
        if (said := _plain(match.group()))
    ]


def _said(text: str) -> list[str]:
    return [_plain(word) for word in _WORDS.findall(text)]


def _stem(language: str, word: str) -> str:
    algorithm = ALGORITHMS.get(language)
    if algorithm is None:
        return _plain(word)
    return str(_stemmer(algorithm).stemWord(_plain(word)))


@cache
def _stemmer(algorithm: str) -> Any:
    return snowballstemmer.stemmer(algorithm)


def _plain(word: str) -> str:
    return word.casefold().replace("ё", "е")  # noqa: RUF001 - Russian
