"""A role's setup flows: what it lists, and each flow it runs, one per plugin at a time.

See docs/architecture/setup.md.
"""

import asyncio
import logging
import secrets
from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import Final
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from felix_protocol import (
    CALLBACK_PATH,
    SetupAnswer,
    SetupDone,
    SetupEnd,
    SetupFailed,
    SetupField,
    SetupForm,
    SetupInfo,
    Setups,
    SetupStart,
    SetupStep,
    SetupValue,
    SetupWait,
)
from felix_runtime.config import Config
from felix_sdk import Plugin, SetupError, SetupFlow

log = logging.getLogger(__name__)

type Send = Callable[[SetupStep | SetupEnd], Awaitable[None]]
"""Where a flow's steps go: to the hub, or from the hub to an admin. A lost link raises."""
type After = Callable[[str], Awaitable[None]]
"""Runs once a plugin's flow is done, given its name: starts its providers anew."""
type RedirectUri = Callable[[], str]
"""Where a login comes back to, on the hub: asked as a flow needs it."""

REPLACED: Final = "Started again elsewhere"
LATE: Final = "Nothing came in time: start again"
NOT_THIS_LOGIN: Final = "That address isn't this login's: start again, and paste the last one"


def callback_of(url: str) -> str:
    """Where a login comes back to on the hub that `url`, ws or wss, reaches."""
    parts = urlsplit(url)
    return urlunsplit(
        ("https" if parts.scheme == "wss" else "http", parts.netloc, CALLBACK_PATH, "", "")
    )


class SetupRunner:
    def __init__(
        self,
        plugins: Sequence[Plugin],
        config: Config,
        *,
        node: str | None = None,
        after: After | None = None,
        redirect_uri: RedirectUri | None = None,
    ) -> None:
        """The flows of the plugins `config` enables, on `node`; None: on the hub. Without
        `redirect_uri`, a login fails."""
        self._flows = {
            plugin.name: plugin.setup_flow.configured(config.plugins[plugin.name])
            for plugin in plugins
            if plugin.setup_flow is not None and plugin.name in config.plugins
        }
        self._node = node
        self._where = "the hub" if node is None else node
        self._after = after
        self._redirect_uri = redirect_uri
        self._running: dict[str, _Flow] = {}
        """By flow id."""
        self._tasks: set[asyncio.Task[None]] = set()

    def __bool__(self) -> bool:
        return bool(self._flows)

    def setups(self) -> Setups:
        return Setups(
            setups=tuple(
                SetupInfo(plugin=name, node=self._node, status=self._status(name, flow))
                for name, flow in self._flows.items()
            )
        )

    def start(self, start: SetupStart, send: Send) -> None:
        """Runs the flow in the background; its steps and end go through `send`."""
        flow = self._flows.get(start.plugin)
        if flow is None:
            why = f"Nothing to set up for {start.plugin} on {self._where}"
            self._spawn(_send(send, SetupEnd(flow=start.flow, step=SetupFailed(text=why))))
            return
        for other in [f for f in self._running.values() if f.plugin == start.plugin]:
            self._stop(other.id, SetupFailed(text=REPLACED))
        running = _Flow(start.flow, start.plugin, flow, send, self._where, self._redirect_uri)
        self._running[start.flow] = running
        self._spawn(self._run(running))

    def answer(self, answer: SetupAnswer) -> None:
        if (flow := self._running.get(answer.flow)) is None:
            log.info("setup: an answer to flow %s, which isn't running", answer.flow)
            return
        flow.answered(answer.values)

    def cancel(self, flow: str) -> None:
        """Stops the flow; no end goes out."""
        self._stop(flow)

    def cancel_all(self) -> None:
        """As the link to whoever started them drops."""
        for flow in list(self._running):
            self._stop(flow)

    async def _run(self, flow: _Flow) -> None:
        try:
            done = await flow.run()
        finally:
            if self._running.get(flow.id) is flow:
                del self._running[flow.id]
        if done and self._after is not None:
            try:
                await self._after(flow.plugin)
            except Exception:
                log.exception("setup: %s: starting it anew failed", flow.plugin)

    def _stop(self, flow: str, end: SetupFailed | None = None) -> None:
        if (running := self._running.pop(flow, None)) is not None:
            running.stop(end)

    def _spawn(self, work: Awaitable[None]) -> None:
        async def run() -> None:
            await work

        task = asyncio.create_task(run())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    @staticmethod
    def _status(name: str, flow: SetupFlow) -> str | None:
        try:
            return flow.status()
        except Exception:
            log.exception("setup: %s: its status failed", name)
            return None


class _Flow:
    """One run of a plugin's flow, as its `Setup`: forms and logins go out, answers come back."""

    def __init__(  # noqa: PLR0913, PLR0917 - the flow, then where it runs and talks
        self,
        id_: str,
        plugin: str,
        flow: SetupFlow,
        send: Send,
        where: str,
        redirect_uri: RedirectUri | None,
    ) -> None:
        self.id = id_
        self.plugin = plugin
        self._flow = flow
        self._send = send
        self._where = where
        self._redirect_uri = redirect_uri
        self._answer: asyncio.Future[dict[str, str]] | None = None
        """While a form or a login waits."""
        self._late = False
        """A wait ran past its time."""
        self._task: asyncio.Task[object] | None = None
        self._stopped = False
        self._stopped_with: SetupFailed | None = None

    async def run(self) -> bool:
        """Whether it's done; its end has gone out. Cancelled without an end, it raises."""
        self._task = asyncio.current_task()
        end: SetupDone | SetupFailed
        if self._stopped:  # before it began
            if self._stopped_with is not None:
                await _send(self._send, SetupEnd(flow=self.id, step=self._stopped_with))
            return False
        try:
            end = await self._flow.run(self)
        except asyncio.CancelledError:
            if self._stopped_with is None or self._task is None:
                raise
            self._task.uncancel()
            end = self._stopped_with
        except SetupError as error:
            end = SetupFailed(text=str(error) or f"{self.plugin} failed")
        except Exception as error:
            if isinstance(error, TimeoutError) and self._late:
                end = SetupFailed(text=LATE)
            else:
                log.exception("setup: %s crashed", self.plugin)
                end = SetupFailed(text=f"{self.plugin} failed: see {self._where}'s log")
        await _send(self._send, SetupEnd(flow=self.id, step=end))
        return isinstance(end, SetupDone)

    def stop(self, end: SetupFailed | None) -> None:
        """Cancels it; `end`, if any, still goes out."""
        self._stopped, self._stopped_with = True, end
        if self._task is not None:
            self._task.cancel()

    def answered(self, values: dict[str, str]) -> None:
        if self._answer is None or self._answer.done():
            log.info("setup: %s: an answer without a form or a login", self.plugin)
            return
        self._answer.set_result(values)

    @property
    def redirect_uri(self) -> str:
        if self._redirect_uri is None:
            raise SetupError(f"A login can't come back to {self._where}")
        return self._redirect_uri()

    async def form(
        self,
        *fields: SetupField,
        text: str | None = None,
        values: Sequence[SetupValue] = (),
        link: str | None = None,
    ) -> dict[str, str]:
        self._answer = answer = asyncio.get_running_loop().create_future()
        step = SetupForm(text=text, values=tuple(values), link=link, fields=fields)
        try:
            await self._send(SetupStep(flow=self.id, step=step))
            given = await answer
        finally:
            self._answer = None
        return _checked(fields, given)

    async def wait[T](
        self,
        text: str,
        until: Awaitable[T],
        *,
        qr: str | None = None,
        link: str | None = None,
        within: float | None = None,
    ) -> T:
        step = SetupWait(text=text, qr=qr, link=link, within=within)
        await self._send(SetupStep(flow=self.id, step=step))
        async with asyncio.timeout(within) as limit:
            try:
                return await until
            finally:
                self._late = limit.expired()

    async def login(
        self, link: str, *, text: str = "Log in and allow Felix", within: float | None = None
    ) -> dict[str, str]:
        state = secrets.token_urlsafe(16)
        step = SetupWait(text=text, link=_with_state(link, state), within=within, login=True)
        self._answer = answer = asyncio.get_running_loop().create_future()
        try:
            await self._send(SetupStep(flow=self.id, step=step))
            async with asyncio.timeout(within) as limit:
                try:
                    given = await answer
                finally:
                    self._late = limit.expired()
        finally:
            self._answer = None
        return _query(given, state)


def _checked(fields: Sequence[SetupField], given: dict[str, str]) -> dict[str, str]:
    answers = {}
    for field in fields:
        value = given.get(field.name, "").strip()
        if not value:
            raise SetupError(f"No answer to «{field.label}»")
        if field.choices and value not in field.choices:
            raise SetupError(f"«{value}» isn't one of the choices for «{field.label}»")
        answers[field.name] = value
    return answers


def _with_state(link: str, state: str) -> str:
    parts = urlsplit(link)
    query = [(name, value) for name, value in parse_qsl(parts.query) if name != "state"]
    return urlunsplit(parts._replace(query=urlencode([*query, ("state", state)])))


def _query(given: Mapping[str, str], state: str) -> dict[str, str]:
    """The query the browser came back with, from the hub or as the address it ended on."""
    if "address" in given:
        given = dict(parse_qsl(urlsplit(given["address"].strip()).query))
    if not secrets.compare_digest(given.get("state", "").encode(), state.encode()):
        raise SetupError(NOT_THIS_LOGIN)
    return {name: value for name, value in given.items() if name != "state"}


async def _send(send: Send, message: SetupStep | SetupEnd) -> None:
    """An end that can't go out is logged: whoever started the flow has left."""
    try:
        await send(message)
    except Exception as error:
        log.info("setup: flow %s's end didn't go out: %s", message.flow, error)
