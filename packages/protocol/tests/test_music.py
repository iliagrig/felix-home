import pytest
from pydantic import BaseModel, ValidationError

from felix_protocol import MusicKind, MusicRequest, Playing, Skip, Volume, VolumeChange


class Args(BaseModel):
    volume: Volume
    by: Skip


def test_a_volume_change_is_a_level_or_a_step() -> None:
    assert VolumeChange(level=30).level == 30
    assert VolumeChange(step=-10).step == -10
    for wrong in ({}, {"level": 30, "step": 10}, {"level": 101}, {"step": -101}):
        with pytest.raises(ValidationError):
            VolumeChange.model_validate(wrong)


def test_volume_and_skip_name_their_parsers() -> None:
    properties = Args.model_json_schema()["properties"]
    assert properties["volume"]["format"] == "volume"
    assert properties["by"]["format"] == "skip"
    assert properties["by"]["enum"] == [1, -1]
    with pytest.raises(ValidationError):
        Args.model_validate({"volume": {"step": 10}, "by": 2})


def test_a_request_names_something() -> None:
    assert MusicRequest(query="Metallica", kind=MusicKind.ARTIST).kind == "artist"
    with pytest.raises(ValidationError):
        MusicRequest(query="")


def test_playing_round_trips() -> None:
    playing = Playing(title="Enter Sandman", artists=("Metallica",), speaker="MBP-ILIA")
    assert Playing.model_validate_json(playing.model_dump_json()) == playing
    assert not playing.paused
