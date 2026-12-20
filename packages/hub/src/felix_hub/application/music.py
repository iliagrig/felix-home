"""The hub's music service, as each node's commands and turns reach it. See
docs/architecture/music.md."""

import asyncio
import logging
from collections import Counter
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from felix_protocol import Actor, MusicFailure, MusicRequest, Playing, VolumeChange
from felix_sdk import MusicError, MusicService

log = logging.getLogger(__name__)


class HubMusic:
    """`service` gives the one running now: it starts anew after its setup."""

    def __init__(self, service: Callable[[], MusicService | None] = lambda: None) -> None:
        self._service = service
        self._lowered: Counter[str] = Counter()
        """Turns and announcements running on each node."""
        self._changes: dict[str, asyncio.Task[None]] = {}
        """Each node's last volume change, which the next waits for: the speaker gets them in
        order."""
        self._tasks: set[asyncio.Task[None]] = set()

    def of(self, actor: Actor) -> NodeMusic:
        return NodeMusic(self._service, actor.node)

    @asynccontextmanager
    async def lowered(self, node: str) -> AsyncIterator[None]:
        """While a turn or an announcement runs on `node`, its speaker plays lower. Neither
        waits for the service, which is a round trip away."""
        self.lower(node)
        try:
            yield
        finally:
            self.restore(node)

    def lower(self, node: str) -> None:
        """`node`'s speaker plays lower until as many `restore`s, without waiting for it."""
        self._lowered[node] += 1
        if self._lowered[node] == 1 and (service := self._service()) is not None:
            self._change(node, service.duck)

    def restore(self, node: str) -> None:
        """Ends one `lower`: after the last, the speaker plays as before."""
        if not self._lowered[node]:
            return
        self._lowered[node] -= 1
        if not self._lowered[node]:
            del self._lowered[node]
            if (service := self._service()) is not None:
                self._change(node, service.unduck)

    def _change(self, node: str, change: Callable[[str], Awaitable[None]]) -> None:
        task = asyncio.ensure_future(_after(self._changes.get(node), change, node))
        self._changes[node] = task
        self._tasks.add(task)

        def done(_: asyncio.Task[None]) -> None:
            self._tasks.discard(task)
            if self._changes.get(node) is task:
                del self._changes[node]

        task.add_done_callback(done)


class NodeMusic:
    """The service, on one node's speaker. A crash is logged and fails as `unreachable`."""

    def __init__(self, service: Callable[[], MusicService | None], node: str) -> None:
        self._service = service
        self._node = node

    async def play(self, what: MusicRequest | None = None) -> Playing:
        return await self._call(lambda service: service.play(self._node, what))

    async def pause(self) -> None:
        await self._call(lambda service: service.pause(self._node))

    async def skip(self, by: int = 1) -> Playing:
        return await self._call(lambda service: service.skip(self._node, by))

    async def volume(self, change: VolumeChange) -> int:
        return await self._call(lambda service: service.volume(self._node, change))

    async def playing(self) -> Playing | None:
        return await self._call(lambda service: service.playing(self._node))

    async def _call[T](self, call: Callable[[MusicService], Awaitable[T]]) -> T:
        if (service := self._service()) is None:
            raise MusicError(MusicFailure.NOT_LINKED, "no music service runs")
        try:
            return await call(service)
        except MusicError:
            raise
        except Exception as error:
            log.exception("%s: the music service crashed", self._node)
            raise MusicError(MusicFailure.UNREACHABLE, "it crashed") from error


async def _quietly(change: Callable[[str], Awaitable[None]], node: str) -> None:
    """Lowering is a courtesy: a failure is logged, never the turn's."""
    try:
        await change(node)
    except MusicError as error:
        log.info("%s: can't change the music's volume: %s", node, error)
    except Exception:
        log.exception("%s: changing the music's volume crashed", node)


async def _after(
    before: asyncio.Task[None] | None, change: Callable[[str], Awaitable[None]], node: str
) -> None:
    if before is not None:
        await before
    await _quietly(change, node)
