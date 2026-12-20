"""Work left for later, kept across restarts and done once due. See docs/architecture/jobs.md."""

import asyncio
import logging
import uuid
from collections.abc import Collection, Sequence
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final, NoReturn, Protocol

from pydantic import AwareDatetime, BaseModel, JsonValue

from felix_hub.application.assistant import Answer
from felix_hub.application.commands import CommandRegistry, TurnContext
from felix_hub.application.home import Registry
from felix_hub.application.music import HubMusic
from felix_hub.application.replies import KINDS, Replies
from felix_protocol import Actor, Failed, Reply, Succeeded
from felix_sdk import Job, JobHandler

log = logging.getLogger(__name__)

GRACE: Final = 60.0
"""Seconds past due a job waits for its node; later, it's dropped. Covers a hub's restart."""


class Scheduled(BaseModel, frozen=True):
    """A job as the hub keeps it."""

    id: str
    at: AwareDatetime
    plugin: str
    actor: Actor
    language: str
    """The turn's, so the reply is said in it."""
    announce: JsonValue = None
    run: str | None = None
    """A handler, `<plugin>.<function>`, to run once due instead: its reply is said."""
    args: JsonValue = None
    elsewhere: bool = False
    """Its node away once due: say it on the connected ones, then why."""


class JobStore(Protocol):
    def load(self) -> list[Scheduled]: ...

    def save(self, jobs: Sequence[Scheduled]) -> None:
        """All of them, replacing what's kept."""
        ...


class InMemory:
    """For `felix chat` and tests: gone when the process ends."""

    def __init__(self, jobs: Sequence[Scheduled] = ()) -> None:
        self.jobs = list(jobs)

    def load(self) -> list[Scheduled]:
        return list(self.jobs)

    def save(self, jobs: Sequence[Scheduled]) -> None:
        self.jobs = list(jobs)


class Announcer(Protocol):
    @property
    def connected(self) -> Collection[str]:
        """The nodes connected now."""
        ...

    async def announce(self, node: str, answer: Answer, *, within: float) -> bool:
        """Says `answer` on `node`; False if it can't within `within` seconds."""
        ...

    async def any_connected(self, *, within: float) -> bool:
        """True once a node is connected; False if none is within `within` seconds."""
        ...


class Jobs:
    """Every plugin's jobs: `of` gives a command its own, `run` does each once due."""

    def __init__(  # noqa: PLR0913 - where jobs keep and how they're said, then what they reach
        self,
        store: JobStore,
        replies: Replies,
        handlers: CommandRegistry | None = None,
        *,
        grace: float = GRACE,
        home: Registry | None = None,
        music: HubMusic | None = None,
    ) -> None:
        """`handlers`: the plugins' `@plugin.job`s, by `<plugin>.<function>`."""
        self._store = store
        self._replies = replies
        self._handlers = handlers or CommandRegistry(())
        self._grace = grace
        self._home = home or Registry()
        self._music = music or HubMusic()
        self._jobs = {job.id: job for job in store.load()}
        self._due: set[str] = set()
        """Those being said: they can't be cancelled any more."""
        self._changed = asyncio.Event()

    def of(self, plugin: str, actor: Actor, language: str) -> PluginJobs:
        """A command's view: its plugin's jobs, scheduled from its actor's node."""
        return PluginJobs(self, plugin, actor, language)

    def schedule(  # noqa: PLR0913 - the plugin's view gives the first three
        self,
        plugin: str,
        actor: Actor,
        language: str,
        at: datetime,
        *,
        announce: Reply | None = None,
        run: JobHandler | None = None,
        args: BaseModel | None = None,
        elsewhere: bool = False,
    ) -> Job:
        if at.tzinfo is None:
            raise ValueError(f"{plugin} scheduled a job at {at} without a time zone")
        if (announce is None) == (run is None):
            raise ValueError(f"{plugin} scheduled a job without a reply or a handler, or both")
        if announce is not None and announce.kind not in KINDS:
            raise ValueError(f"{plugin} scheduled {announce.kind!r}, which isn't a reply kind")
        handler = None if run is None else f"{plugin}.{run.__name__}"
        if handler is not None and handler not in self._handlers:
            raise ValueError(f"{plugin} scheduled {handler}, which isn't its @plugin.job")
        job = Scheduled(
            id=uuid.uuid4().hex,
            at=at.astimezone(UTC),
            plugin=plugin,
            actor=actor,
            language=language,
            announce=None if announce is None else announce.model_dump(mode="json"),
            run=handler,
            args=None if args is None else args.model_dump(mode="json"),
            elsewhere=elsewhere,
        )
        if handler is not None and (kept := self._same(job)):
            return _seen(kept)  # a handler run again after a restart sets the same next job
        self._store.save([*self._jobs.values(), job])  # kept before it counts
        self._jobs[job.id] = job
        self._changed.set()
        return _seen(job)

    def scheduled(self, plugin: str, node: str) -> list[Job]:
        jobs = [
            job
            for job in self._jobs.values()
            if job.plugin == plugin and job.actor.node == node and job.id not in self._due
        ]
        return [_seen(job) for job in sorted(jobs, key=lambda job: job.at)]

    def cancel(self, plugin: str, job_id: str) -> bool:
        job = self._jobs.get(job_id)
        if job is None or job.plugin != plugin or job_id in self._due:
            return False
        self._forget(job)
        self._changed.set()
        return True

    async def run(self, announcer: Announcer) -> NoReturn:
        """Does each job once due, until cancelled."""
        async with asyncio.TaskGroup() as saying:
            while True:
                self._changed.clear()
                now = datetime.now(UTC)
                for job in [job for job in self._waiting() if job.at <= now]:
                    self._due.add(job.id)
                    saying.create_task(self._do(job, announcer))
                soonest = min((job.at for job in self._waiting()), default=None)
                with suppress(TimeoutError):
                    async with asyncio.timeout(_seconds_until(soonest)):
                        await self._changed.wait()

    def _waiting(self) -> list[Scheduled]:
        return [job for job in self._jobs.values() if job.id not in self._due]

    def _same(self, job: Scheduled) -> Scheduled | None:
        return next((kept for kept in self._jobs.values() if _key(kept) == _key(job)), None)

    async def _do(self, job: Scheduled, announcer: Announcer) -> None:
        """Runs its handler even if it's too late to say: a repeating one sets the next."""
        late = (datetime.now(UTC) - job.at).total_seconds()
        text: str | None = ""
        try:
            text = await self._text(job)
            if text is None:
                return
            said = late < self._grace and await self._say(
                job, text, announcer, within=self._grace - late
            )
            if not said:
                log.warning(
                    "%s: dropped a job of %s: not said within %g s of due: %s",
                    job.actor.node,
                    job.plugin,
                    self._grace,
                    text,
                )
        except Exception:
            log.exception("%s: a job of %s crashed: %s", job.actor.node, job.plugin, text)
        finally:
            self._forget(job)

    async def _say(self, job: Scheduled, text: str, announcer: Announcer, *, within: float) -> bool:
        """On its node; with `elsewhere`, on the others while it's away. See the flowchart in
        docs/architecture/jobs.md."""
        language = self._replies.pack_for(job.language)
        node = job.actor.node
        if not job.elsewhere:
            return await announcer.announce(node, Answer(text, language), within=within)
        deadline = asyncio.get_running_loop().time() + within

        def left() -> float:
            return max(0.0, deadline - asyncio.get_running_loop().time())

        while True:
            if node in announcer.connected:
                return await announcer.announce(node, Answer(text, language), within=left())
            if others := sorted(set(announcer.connected) - {node}):
                said = f"{text} {self._replies.said_elsewhere(node, job.language)}"
                saying = (
                    announcer.announce(other, Answer(said, language), within=left())
                    for other in others
                )
                return any(await asyncio.gather(*saying))
            if not await announcer.any_connected(within=left()):
                return False

    async def _text(self, job: Scheduled) -> str | None:
        """What to say: its reply, or its handler's; None if the handler failed."""
        if job.run is None:
            return self._replies.outcome(Succeeded(result=job.announce), job.language)
        jobs = self.of(job.plugin, job.actor, job.language)
        context = TurnContext(
            job.actor,
            jobs,
            self._replies.zone,
            self._home.of(job.actor),
            self._music.of(job.actor),
        )
        outcome = await self._handlers.invoke(job.run, job.args, context)
        if isinstance(outcome, Failed):
            log.warning("%s: %s failed, so its job says nothing", job.actor.node, job.run)
            return None
        return self._replies.outcome(outcome, job.language)

    def _forget(self, job: Scheduled) -> None:
        self._jobs.pop(job.id, None)
        self._due.discard(job.id)
        try:
            self._store.save(list(self._jobs.values()))
        except Exception:
            log.exception("can't save the jobs")


@dataclass(frozen=True)
class PluginJobs:
    """`felix_sdk.Jobs` for one command call."""

    jobs: Jobs
    plugin: str
    actor: Actor
    language: str

    async def schedule(
        self,
        at: datetime,
        *,
        announce: Reply | None = None,
        run: JobHandler | None = None,
        args: BaseModel | None = None,
        elsewhere: bool = False,
    ) -> Job:
        return self.jobs.schedule(
            self.plugin,
            self.actor,
            self.language,
            at,
            announce=announce,
            run=run,
            args=args,
            elsewhere=elsewhere,
        )

    async def scheduled(self) -> list[Job]:
        return self.jobs.scheduled(self.plugin, self.actor.node)

    async def cancel(self, job: Job) -> bool:
        return self.jobs.cancel(self.plugin, job.id)


def _seen(job: Scheduled) -> Job:
    """As the plugin sees it."""
    return Job(id=job.id, at=job.at, announce=job.announce, args=job.args, elsewhere=job.elsewhere)


def _key(job: Scheduled) -> tuple[object, ...]:
    """What makes two jobs the same, ids aside."""
    return (job.plugin, job.actor.node, job.at, job.run, job.args)


def _seconds_until(at: datetime | None) -> float | None:
    return None if at is None else max(0.0, (at - datetime.now(UTC)).total_seconds())
