import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

import pytest

from felix_hub.application.music import HubMusic
from felix_protocol import Actor, MusicFailure, MusicRequest, Playing, VolumeChange
from felix_sdk import MusicError

PLAYING = Playing(title="Enter Sandman", artists=("Metallica",), speaker="MBP-ILIA")


@dataclass
class Service:
    """Notes each call by node; `fails` raises it from every call."""

    calls: list[str] = field(default_factory=list)
    fails: Exception | None = None
    slow: asyncio.Event | None = None
    """Ducking waits for it."""

    async def play(self, node: str, what: MusicRequest | None = None) -> Playing:
        self._call(f"play {node} {what.query if what else None}")
        return PLAYING

    async def pause(self, node: str) -> None:
        self._call(f"pause {node}")

    async def skip(self, node: str, by: int) -> Playing:
        self._call(f"skip {node} {by}")
        return PLAYING

    async def volume(self, node: str, change: VolumeChange) -> int:
        self._call(f"volume {node} {change.step}")
        return 60

    async def playing(self, node: str) -> Playing | None:
        self._call(f"playing {node}")
        return None

    async def duck(self, node: str) -> None:
        if self.slow:
            await self.slow.wait()
        self._call(f"duck {node}")

    async def unduck(self, node: str) -> None:
        self._call(f"unduck {node}")

    def _call(self, call: str) -> None:
        if self.fails:
            raise self.fails
        self.calls.append(call)


def run[T](test: Callable[[], Awaitable[T]]) -> T:
    return asyncio.run(asyncio.wait_for(test(), timeout=5))


async def settled() -> None:
    """Lets background volume changes finish."""
    for _ in range(10):
        await asyncio.sleep(0)


def test_commands_reach_the_service_for_the_callers_node() -> None:
    service = Service()
    music = HubMusic(lambda: service).of(Actor(node="kitchen"))

    async def use() -> None:
        assert await music.play(MusicRequest(query="Metallica")) == PLAYING
        await music.pause()
        assert await music.skip(-1) == PLAYING
        assert await music.volume(VolumeChange(step=10)) == 60
        assert await music.playing() is None

    run(use)
    assert service.calls == [
        "play kitchen Metallica",
        "pause kitchen",
        "skip kitchen -1",
        "volume kitchen 10",
        "playing kitchen",
    ]


def test_without_a_service_music_isnt_linked() -> None:
    with pytest.raises(MusicError) as raised:
        run(HubMusic().of(Actor(node="kitchen")).play)
    assert raised.value.failure == MusicFailure.NOT_LINKED


@pytest.mark.parametrize(
    ("fails", "failure"),
    [
        (MusicError(MusicFailure.NO_SPEAKER), MusicFailure.NO_SPEAKER),
        (RuntimeError("a bug"), MusicFailure.UNREACHABLE),
    ],
)
def test_a_failure_says_why_and_a_crash_is_unreachable(
    fails: Exception, failure: MusicFailure
) -> None:
    music = HubMusic(lambda: Service(fails=fails)).of(Actor(node="kitchen"))
    with pytest.raises(MusicError) as raised:
        run(music.pause)
    assert raised.value.failure == failure


def test_a_turn_lowers_its_nodes_speaker_until_it_ends() -> None:
    service = Service()
    music = HubMusic(lambda: service)

    async def turn() -> None:
        async with music.lowered("kitchen"):
            await settled()
            assert service.calls == ["duck kitchen"]
        await settled()

    run(turn)
    assert service.calls == ["duck kitchen", "unduck kitchen"]


def test_overlapping_turns_lower_once_and_restore_after_the_last() -> None:
    service = Service()
    music = HubMusic(lambda: service)

    async def turns() -> None:
        async with music.lowered("kitchen"):
            async with music.lowered("kitchen"), music.lowered("mac"):
                await settled()
            await settled()
            assert service.calls == ["duck kitchen", "duck mac", "unduck mac"]
        await settled()

    run(turns)
    assert service.calls == ["duck kitchen", "duck mac", "unduck mac", "unduck kitchen"]


def test_restoring_waits_for_lowering_and_the_turn_for_neither() -> None:
    slow = asyncio.Event()
    service = Service(slow=slow)
    music = HubMusic(lambda: service)

    async def quick_turn() -> None:
        async with music.lowered("kitchen"):
            pass
        async with music.lowered("kitchen"):
            pass
        assert service.calls == []
        slow.set()
        await settled()

    run(quick_turn)
    assert service.calls == ["duck kitchen", "unduck kitchen", "duck kitchen", "unduck kitchen"]


def test_a_speaker_that_fails_to_lower_doesnt_fail_the_turn() -> None:
    music = HubMusic(lambda: Service(fails=MusicError(MusicFailure.UNREACHABLE)))

    async def turn() -> None:
        async with music.lowered("kitchen"):
            await settled()
        await settled()

    run(turn)
