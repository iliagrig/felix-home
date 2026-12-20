"""A turn as the node sees it: the phrase goes to the hub, its answer to the speaker.

See docs/architecture/node.md.
"""

from collections.abc import AsyncIterable
from dataclasses import dataclass
from enum import Enum, auto
from typing import Protocol

from felix_protocol import Wake


class Outcome(Enum):
    ANSWERED = auto()
    NOTHING_HEARD = auto()
    FAILED = auto()
    """The hub couldn't answer aloud; its console says why."""


@dataclass(frozen=True)
class Ended:
    outcome: Outcome
    listen: float | None = None
    """Seconds to hear the room for a follow-up, now that the answer has played."""


class TurnError(Exception):
    """The turn failed on this side; the message says why."""


class HubUnreachableError(TurnError):
    """No link to the hub, or it was lost mid-turn."""


class Speaker(Protocol):
    async def play(self, audio: AsyncIterable[bytes], sample_rate: int) -> None:
        """Plays 16-bit mono PCM as it arrives; returns once it's heard."""
        ...


class Hub(Protocol):
    @property
    def online(self) -> bool: ...

    async def quiet(self) -> bool:
        """Returns once no announcement plays, as a phrase mustn't record one; whether one did."""
        ...

    async def turn(
        self,
        phrase: AsyncIterable[bytes],
        speaker: Speaker,
        *,
        wake: Wake | None = None,
        follow_up: bool = False,
    ) -> Ended:
        """Streams the phrase as it's recorded and plays the answer as it arrives.

        `wake`: the wake word started it. `follow_up`: speech started it, once an answer played.
        """
        ...

    async def listened(self) -> None:
        """The last turn's window closed without a phrase: the hub brings the music back up."""
        ...
