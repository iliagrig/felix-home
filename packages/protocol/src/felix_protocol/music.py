"""Music, as a service plays it. See docs/architecture/music.md."""

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, Field, model_validator


class MusicKind(StrEnum):
    TRACK = "track"
    ARTIST = "artist"
    ALBUM = "album"
    PLAYLIST = "playlist"


class MusicRequest(BaseModel, frozen=True):
    """What to play, by name: the agent writes it from the phrase."""

    query: str = Field(
        min_length=1,
        description="The name as the service spells it, in its own script; a song's or"
        " album's artist after it, when said: «Металлику» is Metallica, «Кино» stays Кино,"
        " «В темноте» Нойза is В темноте Noize MC",  # noqa: RUF001 - Russian
    )
    kind: MusicKind | None = Field(default=None, description="What the name is, if it's clear")


class Playing(BaseModel, frozen=True):
    """What a speaker plays, or would on resuming."""

    title: str
    artists: tuple[str, ...]
    album: str | None = None
    speaker: str
    """As the service names it."""
    paused: bool = False


class MusicFailure(StrEnum):
    """Why a music command failed."""

    NOT_LINKED = "not_linked"
    """No service is enabled, or it isn't linked to an account."""
    RELINK = "relink"
    """The login lapsed: link it again."""
    NO_SPEAKER = "no_speaker"
    """The node's speaker isn't on, and none plays."""
    NOT_FOUND = "not_found"
    """Nothing by that name."""
    PREMIUM = "premium"
    """The account can't be controlled."""
    UNREACHABLE = "unreachable"
    """The service didn't answer."""


class VolumeChange(BaseModel, frozen=True):
    """To a level, or by a step from the volume now."""

    level: int | None = Field(default=None, ge=0, le=100, description="0 to 100")
    step: int | None = Field(default=None, ge=-100, le=100, description="Up or down from now")

    @model_validator(mode="after")
    def _says_one(self) -> VolumeChange:
        if (self.level is None) == (self.step is None):
            raise ValueError("a level or a step, not both")
        return self


Volume = Annotated[
    VolumeChange,
    Field(
        description="A level, or a step up or down",
        json_schema_extra={"format": "volume"},
    ),
]
"""«громкость 30», «на полную» as a level; «громче», «тише» as a step."""

Skip = Annotated[
    Literal[1, -1],
    Field(
        description="1 for the next track, -1 for the previous",
        json_schema_extra={"format": "skip"},
    ),
]
"""«дальше», «следующий трек» as 1; «предыдущий трек», «назад» as -1."""
