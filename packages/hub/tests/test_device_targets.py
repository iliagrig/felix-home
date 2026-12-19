from importlib.resources import files

import pytest
from pydantic import JsonValue

from felix_hub.adapters.device_targets import BrightnessWords, DeviceTargets, OnOffWords, ShadeWords
from felix_protocol import Device, DeviceKind

WORDS = files("felix_hub") / "language"
HOME = (
    Device(id="tuya:1", name="Люстра", room="Гостиная", kind=DeviceKind.LIGHT),
    Device(id="tuya:2", name="Свет", room="Кухня", kind=DeviceKind.LIGHT),
    Device(id="tuya:3", name="Настольная лампа", room="Спальня", kind=DeviceKind.LIGHT),
    Device(id="tuya:4", name="Гирлянда", room="Гостиная", kind=DeviceKind.PLUG),
    Device(id="hue:1", name="Desk lamp", room="Living room", kind=DeviceKind.LIGHT),
)
TARGETS = DeviceTargets(WORDS, lambda: HOME)


@pytest.mark.parametrize(
    ("language", "phrase", "target"),
    [
        ("ru", "включи люстру", {"device": "Люстра"}),
        ("ru", "выключи Люстру в гостиной", {"device": "Люстра", "room": "Гостиная"}),
        ("ru", "включи настольную лампу", {"device": "Настольная лампа"}),
        ("ru", "выключи свет на кухне", {"kind": "light", "room": "Кухня"}),
        ("ru", "погаси свет", {"kind": "light"}),
        ("ru", "выключи все розетки", {"kind": "plug"}),
        ("ru", "включи свет в спальне", {"kind": "light", "room": "Спальня"}),
        ("en", "turn on the desk lamp", {"device": "Desk lamp"}),
        ("en", "turn the lights off in the living room", {"kind": "light", "room": "Living room"}),
        ("en", "switch off the plugs", {"kind": "plug"}),
    ],
)
def test_a_target_is_read(language: str, phrase: str, target: JsonValue) -> None:
    assert TARGETS.read(phrase, language) == target


@pytest.mark.parametrize(
    "phrase",
    [
        "включи музыку",
        "включи люстру и гирлянду",  # two devices: the agent's
        "выключи свет на кухне и в спальне",  # two rooms
        "выключи свет и розетки",  # two kinds
        "выключи свет в прихожей",  # a room the home hasn't
        "включи люстру на балконе",
    ],
)
def test_what_isnt_one_target_is_left_to_the_agent(phrase: str) -> None:
    assert TARGETS.read(phrase, "ru") is None


def test_a_room_the_home_hasnt_is_left_to_the_agent_in_english_too() -> None:
    assert TARGETS.read("turn off the lights in the hallway", "en") is None
    assert TARGETS.read("turn off the lights in living room", "en") == {
        "kind": "light",
        "room": "Living room",
    }


def test_names_and_rooms_are_heard_as_x() -> None:
    phrase = "выключи люстру в гостиной"
    spans = TARGETS.where(phrase, "ru")
    assert [phrase[start:end] for start, end in spans] == ["люстру", "гостиной"]


def test_a_lamp_called_like_a_kind_isnt_heard_as_x() -> None:
    assert TARGETS.where("погаси свет", "ru") == []


def test_names_come_from_the_home_as_it_is_now() -> None:
    home: list[Device] = []
    targets = DeviceTargets(WORDS, lambda: home)
    assert targets.read("включи чайник", "ru") is None
    home.append(Device(id="tuya:9", name="Чайник", room=None, kind=DeviceKind.PLUG))
    assert targets.read("включи чайник", "ru") == {"device": "Чайник"}


@pytest.mark.parametrize(
    ("language", "phrase", "on"),
    [
        ("ru", "включи свет", True),
        ("ru", "выключи свет", False),
        ("ru", "погаси свет", False),
        ("ru", "зажги свет", True),
        ("en", "turn on the lamp", True),
        ("en", "turn off the light on the porch", False),
        ("en", "turn the lamp off", False),
        ("en", "switch the fan on", True),
    ],
)
def test_on_or_off_is_read(language: str, phrase: str, on: bool) -> None:
    assert OnOffWords(WORDS).read(phrase, language) is on


def test_neither_on_nor_off() -> None:
    assert OnOffWords(WORDS).read("какая погода", "ru") is None


@pytest.mark.parametrize(
    ("language", "phrase", "brightness"),
    [
        ("ru", "яркость 30 процентов", {"level": 0.3}),
        ("ru", "яркость тридцать процентов", {"level": 0.3}),
        ("ru", "сделай кровать на 45%", {"level": 0.45}),
        ("ru", "яркость кровати 70", {"level": 0.7}),
        ("ru", "свет на полную", {"level": 1.0}),
        ("ru", "максимальная яркость", {"level": 1.0}),
        ("ru", "на минимум", {"level": 0.01}),
        ("ru", "сделай свет ярче", {"step": 0.25}),
        ("ru", "приглуши свет", {"step": -0.25}),
        ("en", "set the lamp to 50 percent", {"level": 0.5}),
        ("en", "dim the lights", {"step": -0.25}),
        ("en", "brightness 30", {"level": 0.3}),
    ],
)
def test_a_brightness_is_read(language: str, phrase: str, brightness: JsonValue) -> None:
    assert BrightnessWords(WORDS).read(phrase, language) == brightness


@pytest.mark.parametrize(
    "phrase",
    [
        "сделай кровать синей",
        "яркость две трети",  # a fraction, not 2 %
        "яркость 30 на кухне",  # a number not at the end: not surely the brightness
        "яркость 150 процентов",
        "сделай ярче на 30 процентов",  # a level and a step
    ],
)
def test_what_isnt_one_brightness_is_left_to_the_agent(phrase: str) -> None:
    assert BrightnessWords(WORDS).read(phrase, "ru") is None


@pytest.mark.parametrize(
    ("language", "phrase", "shade"),
    [
        ("ru", "сделай кровать синей", {"colour": {"hue": 240, "saturation": 1.0}}),
        ("ru", "сделай свет голубым", {"colour": {"hue": 190, "saturation": 1.0}}),
        ("ru", "тёплый свет", {"white": 0.0}),
        ("ru", "тёплый белый свет", {"white": 0.0}),
        ("ru", "сделай свет белым", {"white": 0.5}),
        ("ru", "холодный свет", {"white": 1.0}),
        ("en", "make the lamp cyan", {"colour": {"hue": 190, "saturation": 1.0}}),
        ("en", "make the lights blue", {"colour": {"hue": 240, "saturation": 1.0}}),
        ("en", "cool white", {"white": 1.0}),
    ],
)
def test_a_shade_is_read(language: str, phrase: str, shade: JsonValue) -> None:
    assert ShadeWords(WORDS).read(phrase, language) == shade


@pytest.mark.parametrize(
    "phrase", ["сделай кровать бирюзовой", "сделай красную лампу синей", "яркость 30 процентов"]
)
def test_what_isnt_one_listed_shade_is_left_to_the_agent(phrase: str) -> None:
    assert ShadeWords(WORDS).read(phrase, "ru") is None


def test_colours_are_heard_as_blue_whites_as_said_and_levels_as_x() -> None:
    shades, levels = ShadeWords(WORDS), BrightnessWords(WORDS)
    text = "make the lamp warm, then cyan"
    assert [text[start:end] for start, end in shades.where(text, "en")] == ["cyan"]
    assert shades.where("на улице холодно", "ru") == []
    assert (shades.heard_as("ru"), shades.heard_as("en")) == ("синий", "blue")
    text = "яркость 30 процентов, потом 40%"
    assert [text[start:end] for start, end in levels.where(text, "ru")] == ["30", "40"]
