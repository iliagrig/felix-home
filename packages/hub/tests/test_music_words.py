from importlib.resources import files

import pytest
from pydantic import JsonValue

from felix_hub.adapters.music_words import SkipWords, VolumeWords
from felix_protocol import VolumeChange

PACKS = files("felix_hub") / "language"
VOLUME = VolumeWords(PACKS)
SKIP = SkipWords(PACKS)


@pytest.mark.parametrize(
    ("text", "language", "volume"),
    [
        ("громче", "ru", {"step": 10}),
        ("сделай потише", "ru", {"step": -10}),
        ("громкость 30 процентов", "ru", {"level": 30}),
        ("громкость на тридцать", "ru", {"level": 30}),
        ("музыку на полную", "ru", {"level": 100}),
        ("громкость на минимум", "ru", {"level": 10}),
        ("громкость 0", "ru", {"level": 0}),
        ("louder", "en", {"step": 10}),
        ("turn it down", "en", {"step": -10}),
        ("set the volume to 40 percent", "en", {"level": 40}),
        ("volume 25%", "en", {"level": 25}),
    ],
)
def test_a_volume_is_a_level_or_a_step(text: str, language: str, volume: JsonValue) -> None:
    assert VOLUME.read(text, language) == volume
    VolumeChange.model_validate(volume)


@pytest.mark.parametrize(
    ("text", "language"),
    [
        ("громче и тише", "ru"),  # two readings: the agent's
        ("громкость 150 процентов", "ru"),
        ("включи музыку", "ru"),
        ("louder", "de"),  # no word list
    ],
)
def test_no_volume(text: str, language: str) -> None:
    assert VOLUME.read(text, language) is None


def test_a_level_is_heard_as_x() -> None:
    text = "громкость 30 процентов"
    assert [text[start:end] for start, end in VOLUME.where(text, "ru")] == ["30"]


@pytest.mark.parametrize(
    ("text", "language", "by"),
    [
        ("дальше", "ru", 1),
        ("включи следующую песню", "ru", 1),
        ("вперёд", "ru", 1),
        ("переключи песню", "ru", 1),
        ("предыдущий трек", "ru", -1),
        ("верни назад", "ru", -1),
        ("next song", "en", 1),
        ("skip this one", "en", 1),
        ("previous track", "en", -1),
        ("go back", "en", -1),
    ],
)
def test_a_skip_goes_forward_or_back(text: str, language: str, by: int) -> None:
    assert SKIP.read(text, language) == by


def test_both_ways_are_for_the_agent() -> None:
    assert SKIP.read("дальше или назад", "ru") is None
