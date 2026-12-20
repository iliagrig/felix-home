"""Music services: one behind a port, the skill `music` says the words. See
docs/architecture/music.md."""

from typing import Protocol, runtime_checkable

from felix_protocol import MusicFailure, MusicRequest, Playing, VolumeChange


class MusicError(Exception):
    """A music command failed: `failure` says why to the person, the message to the log."""

    def __init__(self, failure: MusicFailure, why: str = "") -> None:
        super().__init__(f"{failure}: {why}" if why else failure.value)
        self.failure = failure


@runtime_checkable
class MusicService(Protocol):
    """Plays on the speaker it keeps for each node. Every method raises MusicError."""

    async def play(self, node: str, what: MusicRequest | None = None) -> Playing:
        """`what` by name, the best match; None resumes, else plays the account's liked songs."""
        ...

    async def pause(self, node: str) -> None: ...

    async def skip(self, node: str, by: int) -> Playing:
        """1 for the next track, -1 for the previous."""
        ...

    async def volume(self, node: str, change: VolumeChange) -> int:
        """The volume set, 0 to 100."""
        ...

    async def playing(self, node: str) -> Playing | None:
        """None: nothing to resume either."""
        ...

    async def duck(self, node: str) -> None:
        """Felix starts listening on `node`: its speaker plays lower, if it plays."""
        ...

    async def unduck(self, node: str) -> None:
        """Felix stopped listening: back to the volume before, or to the one a command set."""
        ...


class Music(Protocol):
    """The home's music service, on the caller's node's speaker. The hub provides it."""

    async def play(self, what: MusicRequest | None = None) -> Playing: ...

    async def pause(self) -> None: ...

    async def skip(self, by: int = 1) -> Playing: ...

    async def volume(self, change: VolumeChange) -> int: ...

    async def playing(self) -> Playing | None: ...
