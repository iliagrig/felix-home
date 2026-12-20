"""Fakes for testing plugins without a hub."""

import asyncio
from collections.abc import AsyncIterator, Awaitable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, tzinfo

from pydantic import BaseModel

from felix_protocol import (
    Actor,
    Device,
    DeviceState,
    MusicFailure,
    MusicRequest,
    Playing,
    Reply,
    SetupField,
    SetupForm,
    SetupValue,
    SetupWait,
    Target,
    VolumeChange,
)
from felix_sdk.devices import DeviceFailure
from felix_sdk.jobs import Job, JobHandler
from felix_sdk.music import MusicError
from felix_sdk.providers import Message, Replay, Tool, ToolCall


@dataclass
class FakeJobs:
    """Keeps jobs in memory and never says or runs them."""

    jobs: list[Job] = field(default_factory=list)

    async def schedule(
        self,
        at: datetime,
        *,
        announce: Reply | None = None,
        run: JobHandler | None = None,
        args: BaseModel | None = None,
        elsewhere: bool = False,
    ) -> Job:
        if (announce is None) == (run is None):
            raise ValueError("a job needs a reply to say or a handler to run")
        job = Job(
            id=str(len(self.jobs) + 1),
            at=at,
            announce=None if announce is None else announce.model_dump(mode="json"),
            args=None if args is None else args.model_dump(mode="json"),
            elsewhere=elsewhere,
        )
        if run is not None:
            same = (kept for kept in self.jobs if (kept.at, kept.args) == (job.at, job.args))
            if kept := next(same, None):
                return kept
        self.jobs.append(job)
        return job

    async def scheduled(self) -> list[Job]:
        return sorted(self.jobs, key=lambda job: job.at)

    async def cancel(self, job: Job) -> bool:
        if job not in self.jobs:
            return False
        self.jobs.remove(job)
        return True


@dataclass
class FakeHome:
    """`devices`, with the caller's node in `room`; those in `failures` fail as given."""

    devices: Sequence[Device] = ()
    room: str | None = None
    failures: Mapping[str, DeviceFailure] = field(default_factory=dict)
    now: dict[str, DeviceState] = field(default_factory=dict)
    """Each device's state, by id, as `states` reads it: off if not given."""
    sets: list[tuple[str, DeviceState]] = field(default_factory=list)
    """What was set, in order."""

    def find(self, target: Target) -> list[Device]:
        room = target.room or (None if target.device else self.room)
        return [
            device
            for device in self.devices
            if (target.device is None or device.name == target.device)
            and (target.kind is None or device.kind == target.kind)
            and (room is None or device.room == room)
        ]

    async def set(
        self, devices: Sequence[Device], state: DeviceState
    ) -> Mapping[str, DeviceFailure]:
        failed = {
            device.id: self.failures[device.id] for device in devices if device.id in self.failures
        }
        self.sets += [(device.id, state) for device in devices if device.id not in failed]
        return failed

    async def states(self, devices: Sequence[Device]) -> Mapping[str, DeviceState | DeviceFailure]:
        return {
            device.id: self.failures.get(device.id)
            or self.now.get(device.id, DeviceState(on=False))
            for device in devices
        }


@dataclass
class FakeMusic:
    """One speaker: any name plays `found`; with `failure`, every call fails so."""

    now: Playing | None = None
    """What plays, or is paused; None: nothing to resume, so `found` plays."""
    found: Playing = field(
        default_factory=lambda: Playing(
            title="Enter Sandman", artists=("Metallica",), speaker="Speaker"
        )
    )
    level: int = 50
    failure: MusicFailure | None = None
    asked: list[MusicRequest | None] = field(default_factory=list)
    """What `play` was asked for, in order; None: resume."""

    async def play(self, what: MusicRequest | None = None) -> Playing:
        self._check()
        self.asked.append(what)
        playing = self.found if what is not None or self.now is None else self.now
        self.now = playing.model_copy(update={"paused": False})
        return self.now

    async def pause(self) -> None:
        self._check()
        if self.now is not None:
            self.now = self.now.model_copy(update={"paused": True})

    async def skip(self, by: int = 1) -> Playing:
        self._check()
        if self.now is None:
            raise MusicError(MusicFailure.NO_SPEAKER, "nothing plays")
        self.now = self.now.model_copy(
            update={"title": f"{self.now.title} {by:+d}", "paused": False}
        )
        return self.now

    async def volume(self, change: VolumeChange) -> int:
        self._check()
        level = change.level if change.level is not None else self.level + (change.step or 0)
        self.level = max(0, min(100, level))
        return self.level

    async def playing(self) -> Playing | None:
        self._check()
        return self.now

    def _check(self) -> None:
        if self.failure is not None:
            raise MusicError(self.failure)


@dataclass(frozen=True)
class FakeContext:
    actor: Actor = field(default_factory=lambda: Actor(node="test"))
    jobs: FakeJobs = field(default_factory=FakeJobs)
    zone: tzinfo = UTC
    home: FakeHome = field(default_factory=FakeHome)
    music: FakeMusic = field(default_factory=FakeMusic)


type Step = Sequence[str | ToolCall | Replay | Exception]


@dataclass
class Asked:
    system: str
    messages: list[Message]
    tools: list[Tool]


@dataclass
class FakeLanguageModel:
    """Writes `steps` in order, one per `respond`: an exception in a step is raised there."""

    steps: list[Step]
    asked: list[Asked] = field(default_factory=list)

    async def respond(
        self, system: str, messages: Sequence[Message], tools: Sequence[Tool]
    ) -> AsyncIterator[str | ToolCall | Replay]:
        self.asked.append(Asked(system, list(messages), list(tools)))
        if not self.steps:
            raise AssertionError(f"asked for step {len(self.asked)}, given {len(self.asked) - 1}")
        for item in self.steps.pop(0):
            if isinstance(item, Exception):
                raise item
            yield item


@dataclass
class FakeSetup:
    """Answers forms and logins from `answers`, in order, and keeps each step it shows; waits as
    the flow asks, `within` included."""

    answers: list[dict[str, str]] = field(default_factory=list)
    """A login's: the query the browser came back with, without `state`."""
    steps: list[SetupForm | SetupWait] = field(default_factory=list)
    redirect_uri: str = "http://127.0.0.1:8765/setup/callback"

    async def form(
        self,
        *fields: SetupField,
        text: str | None = None,
        values: Sequence[SetupValue] = (),
        link: str | None = None,
    ) -> dict[str, str]:
        self.steps.append(SetupForm(text=text, values=tuple(values), link=link, fields=fields))
        if not self.answers:
            raise AssertionError(f"form {len(self.steps)} asked, no answer left")
        answer = self.answers.pop(0)
        return {field.name: answer[field.name].strip() for field in fields}

    async def wait[T](
        self,
        text: str,
        until: Awaitable[T],
        *,
        qr: str | None = None,
        link: str | None = None,
        within: float | None = None,
    ) -> T:
        self.steps.append(SetupWait(text=text, qr=qr, link=link, within=within))
        return await asyncio.wait_for(until, within)

    async def login(
        self, link: str, *, text: str = "Log in and allow Felix", within: float | None = None
    ) -> dict[str, str]:
        self.steps.append(SetupWait(text=text, link=link, within=within, login=True))
        if not self.answers:
            raise AssertionError(f"login {len(self.steps)} asked, no answer left")
        return self.answers.pop(0)
