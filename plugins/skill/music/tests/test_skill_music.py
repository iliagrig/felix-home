import asyncio

import pytest
from pydantic import JsonValue

from felix_sdk import MusicFailure, MusicKind, MusicRequest, Playing
from felix_sdk.testing import FakeContext, FakeMusic
from felix_skill_music import plugin

ONE = Playing(title="One", artists=("Metallica",), album="…And Justice for All", speaker="Mac")


def run(command: str, music: FakeMusic, args: JsonValue = None) -> JsonValue:
    return asyncio.run(plugin.commands[f"music.{command}"].run(FakeContext(music=music), args))


def test_resume_plays_what_was_paused() -> None:
    music = FakeMusic(now=ONE.model_copy(update={"paused": True}))
    result = run("resume", music)
    assert result == {"kind": "music_playing", "title": "One", "artists": ["Metallica"]}
    assert music.asked == [None]


def test_a_name_is_played_as_the_agent_wrote_it() -> None:
    music = FakeMusic()
    result = run("play", music, {"query": "Metallica", "kind": "artist"})
    assert result == {"kind": "music_playing", "title": "Enter Sandman", "artists": ["Metallica"]}
    assert music.asked == [MusicRequest(query="Metallica", kind=MusicKind.ARTIST)]


def test_pause() -> None:
    music = FakeMusic(now=ONE)
    assert run("pause", music) == {"kind": "music_paused"}
    assert music.now is not None
    assert music.now.paused


@pytest.mark.parametrize(("args", "title"), [({}, "One +1"), ({"by": -1}, "One -1")])
def test_skip_goes_the_way_said_next_unless_told(args: JsonValue, title: str) -> None:
    result = run("skip", FakeMusic(now=ONE), args)
    assert result == {"kind": "music_playing", "title": title, "artists": ["Metallica"]}


@pytest.mark.parametrize(
    ("change", "level"), [({"step": 10}, 60), ({"step": -10}, 40), ({"level": 30}, 30)]
)
def test_volume_says_the_level_it_set(change: JsonValue, level: int) -> None:
    result = run("volume", FakeMusic(level=50), {"volume": change})
    assert result == {"kind": "music_volume", "level": level}


def test_whats_playing_names_the_album_and_whether_paused() -> None:
    result = run("playing", FakeMusic(now=ONE.model_copy(update={"paused": True})))
    assert result == {
        "kind": "now_playing",
        "title": "One",
        "artists": ["Metallica"],
        "album": "…And Justice for All",
        "paused": True,
    }


def test_nothing_playing() -> None:
    assert run("playing", FakeMusic()) == {"kind": "nothing_playing"}


@pytest.mark.parametrize(
    ("command", "args"),
    [
        ("resume", None),
        ("play", {"query": "Metallica"}),
        ("pause", None),
        ("skip", {}),
        ("volume", {"volume": {"step": 10}}),
        ("playing", None),
    ],
)
def test_every_command_says_why_the_service_failed(command: str, args: JsonValue) -> None:
    result = run(command, FakeMusic(now=ONE, failure=MusicFailure.RELINK), args)
    assert result == {"kind": "music_failed", "failure": "relink"}
