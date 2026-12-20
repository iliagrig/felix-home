"""The node's link to its hub: kept open, reconnecting, one turn at a time.

See docs/architecture/node.md#connection.
"""

import asyncio
import logging
import sys
import time
from collections.abc import AsyncIterable, AsyncIterator, Callable, Coroutine
from contextlib import suppress
from functools import partial
from http import HTTPStatus
from typing import Final, Literal, NoReturn

from pydantic import TypeAdapter, ValidationError
from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import ConnectionClosed, InvalidHandshake, InvalidStatus, InvalidURI
from websockets.frames import CloseCode
from websockets.typing import Subprotocol

from felix_node.application.talk import Ended, HubUnreachableError, Outcome, Speaker, TurnError
from felix_protocol import (
    LARGEST_FRAME,
    SUBPROTOCOL,
    Announce,
    AnnounceEnd,
    DeviceGot,
    Devices,
    DeviceSet,
    GetDevice,
    Hello,
    HubMessage,
    ListenEnd,
    PhraseEnd,
    PhraseStart,
    SetDevice,
    SetupAnswer,
    SetupCancel,
    SetupEnd,
    SetupStart,
    SetupStep,
    Speak,
    TurnEnd,
    Wake,
    Welcome,
)
from felix_runtime.setup import SetupRunner
from felix_runtime.state import HubKey
from felix_sdk import DeviceDriver, DeviceUnreachableError

log = logging.getLogger(__name__)

PING_EVERY: Final = 10.0
"""Seconds; a pong takes as long at most, so a silent drop is noticed within twice that."""
PONG_WITHIN: Final = 3.0
"""Seconds for the pong to a phrase's first ping: a dead link is noticed while the user talks."""
ANSWER_WITHIN: Final = 10.0
"""Seconds the hub may stay silent once the phrase has ended."""
FIRST_RETRY: Final = 1.0
LAST_RETRY: Final = 10.0
"""Seconds between attempts to connect: the first doubles up to the last."""
CLOSE_WITHIN: Final = 2.0
"""Seconds for a closing handshake: a dead link never completes one."""

_messages: Final = TypeAdapter[HubMessage](HubMessage)


class HubRefusedError(Exception):
    """The hub won't take this node: retrying can't help; the message says what to do."""


class JoinError(Exception):
    """Joining failed; the message says why and what to do."""


class _Lost:
    """The connection closed mid-turn."""

    def __init__(self, why: str) -> None:
        self.why = why


class _BrokenProtocolError(Exception):
    """The hub broke the protocol; the message says how."""


type _Reply = HubMessage | bytes | _Lost


async def join(url: str, code: str, hello: Hello) -> str:
    """The token the hub at `url` gives this node for an invite's `code`."""
    try:
        connection = await connect(
            url,
            additional_headers={"Authorization": f"Bearer {code}"},
            subprotocols=[Subprotocol(SUBPROTOCOL)],
            compression=None,
            close_timeout=CLOSE_WITHIN,
            max_size=LARGEST_FRAME,
        )
    except InvalidURI:
        raise JoinError(f"{url} isn't a ws:// or wss:// URL") from None
    except InvalidStatus as error:
        raise JoinError(_join_refused(url, error.response.status_code)) from None
    except (OSError, TimeoutError, InvalidHandshake) as error:
        raise JoinError(f"can't reach the hub at {url}: {_why(error)}") from None
    async with connection:
        try:
            await connection.send(hello.model_dump_json())
            async with asyncio.timeout(ANSWER_WITHIN):
                frame = await connection.recv()
        except ConnectionClosed:
            raise JoinError(f"the hub at {url} refused: {_closed(connection)}") from None
        except TimeoutError:
            raise JoinError(
                f"the hub at {url} sent no welcome within {ANSWER_WITHIN:g} s"
            ) from None
    with suppress(ValidationError):
        if isinstance(welcome := _messages.validate_json(frame), Welcome):
            return welcome.token
    raise JoinError(f"the hub at {url} sent no welcome")


def _join_refused(url: str, status: int) -> str:
    if status == HTTPStatus.UNAUTHORIZED:
        return (
            f"the hub at {url} refused the code: mistyped, used or expired; run felix invite again"
        )
    if status == HTTPStatus.BAD_REQUEST:
        return _other_protocol(url)
    return f"the hub at {url} answered HTTP {status}"


class HubLink:
    def __init__(  # noqa: PLR0913 - where the hub is, then what the node offers it
        self,
        find: Callable[[], HubKey | None],
        hello: Hello,
        *,
        joined: bool = False,
        speaker: Speaker | None = None,
        devices: DeviceDriver | None = None,
        setup: SetupRunner | None = None,
    ) -> None:
        """`find` says, before each attempt, where the hub is and which token it takes.

        A `joined` hub's refusal is final: it removed this node. The local hub's token changes
        as it restarts, so its refusal is retried.

        Announcements play on `speaker`; a node without one shouldn't declare `audio_out`.
        The hub learns and sets `devices`, every driver's; a node without them shouldn't declare
        `devices`. The hub lists and starts the flows `setup` runs; a node without them shouldn't
        declare `setup`.
        """
        self._find = find
        self._joined = joined
        self._url = ""
        """The hub's, as last found."""
        self._hello = hello
        self._connection: ClientConnection | None = None
        self._replies: asyncio.Queue[_Reply] | None = None
        """The current turn's, while one runs."""
        self._turns = 0
        self._speaker = speaker
        self._announcement: asyncio.Queue[bytes | None] | None = None
        """The open announcement's audio, from `announce` to `announce_end`."""
        self._announcing: asyncio.Task[None] | None = None
        """Plays the last announcement, until it's heard."""
        self._abandoned = False
        self._unreachable_said = False
        self._closing: set[asyncio.Task[None]] = set()
        self._devices = devices
        self._setup = setup
        self._serving: set[asyncio.Task[None]] = set()
        self.tried = asyncio.Event()
        """Set once the first attempt to connect has succeeded or failed."""

    @property
    def online(self) -> bool:
        return self._connection is not None

    @property
    def url(self) -> str:
        """The hub's, as last dialed."""
        return self._url

    async def run(self) -> NoReturn:
        """Keeps a connection to the hub; ends only by raising `HubRefusedError`."""
        retry = FIRST_RETRY
        while True:
            if (key := self._find()) is None:
                self._unreachable("no hub runs on this machine, and this node joined none")
            elif (connection := await self._connect(key)) is not None:
                await self._use(connection)
                retry = FIRST_RETRY
            self.tried.set()
            await asyncio.sleep(retry)
            retry = min(retry * 2, LAST_RETRY)

    async def _connect(self, key: HubKey) -> ClientConnection | None:
        """None if the hub can't be reached now."""
        self._url = key.url
        try:
            return await connect(
                key.url,
                additional_headers={"Authorization": f"Bearer {key.token}"},
                subprotocols=[Subprotocol(SUBPROTOCOL)],
                compression=None,
                ping_interval=PING_EVERY,
                ping_timeout=PING_EVERY,
                close_timeout=CLOSE_WITHIN,
                max_size=LARGEST_FRAME,
            )
        except InvalidStatus as error:
            status = error.response.status_code
            if status == HTTPStatus.BAD_REQUEST:
                raise HubRefusedError(_other_protocol(key.url)) from None
            if status == HTTPStatus.UNAUTHORIZED and self._joined:
                raise HubRefusedError(
                    f"the hub at {key.url} refused this node: {_body(error)};"
                    " to join it again, run felix invite on the hub"
                ) from None
            if status == HTTPStatus.UNAUTHORIZED:
                # A hub that restarts writes its new token a moment after it listens.
                self._unreachable(f"refused the token: {_body(error)}", key.url)
            else:
                self._unreachable(f"HTTP {status}", key.url)
        except (OSError, TimeoutError, InvalidHandshake) as error:
            self._unreachable(_why(error), key.url)
        return None

    async def quiet(self) -> bool:
        """Returns once no announcement plays; whether one did."""
        if self._announcing and not self._announcing.done():
            await asyncio.wait([self._announcing])
            return True
        return False

    async def turn(
        self,
        phrase: AsyncIterable[bytes],
        speaker: Speaker,
        *,
        wake: Wake | None = None,
        follow_up: bool = False,
    ) -> Ended:
        connection = self._connection
        if connection is None:
            raise HubUnreachableError("not connected")
        self._turns += 1
        self._replies = asyncio.Queue()
        start = PhraseStart(turn=self._turns, wake=wake, follow_up=follow_up)
        turn = _Turn(connection, start, self._replies, speaker)
        try:
            return await turn.run(phrase)
        except _BrokenProtocolError as error:
            self._abandon(connection, CloseCode.PROTOCOL_ERROR, str(error))
            raise HubUnreachableError(f"the hub broke the protocol: {error}") from None
        except TimeoutError:
            self._abandoned = True
            connection.transport.abort()  # the link is dead, or the hub hangs
            raise HubUnreachableError(turn.late) from None
        except ConnectionClosed:
            raise HubUnreachableError(_closed(connection)) from None
        except TurnError:
            raise  # the hub ended the turn: the link is fine
        except BaseException:
            self._abandon(connection, CloseCode.NORMAL_CLOSURE, "the node gave up the turn")
            raise
        finally:
            self._replies = None

    async def listened(self) -> None:
        if (connection := self._connection) is None or not self._turns:
            return  # the link was lost: the hub has restored the music already
        with suppress(ConnectionClosed):
            await connection.send(ListenEnd(turn=self._turns).model_dump_json())

    async def _use(self, connection: ClientConnection) -> None:
        """Until the connection closes."""
        self._abandoned = False
        reporting: asyncio.Task[None] | None = None
        async with connection:
            try:
                await connection.send(self._hello.model_dump_json())
                self._connection, self._unreachable_said = connection, False
                _say(f"felix-node: connected to {self._url} as {self._hello.node}")
                self.tried.set()
                if self._setup is not None:
                    await connection.send(self._setup.setups().model_dump_json())
                if self._devices is not None:
                    reporting = asyncio.create_task(self._report(connection, self._devices))
                async for frame in connection:
                    self._route(frame, connection)
            except _BrokenProtocolError as error:
                _error(f"felix-node: the hub broke the protocol: {error}")
                await connection.close(CloseCode.PROTOCOL_ERROR, str(error))
            except ConnectionClosed:
                pass
            finally:
                self._connection = None
                self._end_announcement()  # the speaker plays what came
                if reporting:
                    reporting.cancel()
                if self._setup is not None:
                    self._setup.cancel_all()  # nobody is left to answer them
        why = _closed(connection)
        if self._replies:
            self._replies.put_nowait(_Lost(why))
        if connection.close_code == CloseCode.POLICY_VIOLATION:
            raise HubRefusedError(why)
        if not self._abandoned:
            _error(f"felix-node: lost the hub: {why}; reconnecting")

    def _route(self, frame: str | bytes, connection: ClientConnection) -> None:
        reply: _Reply = frame if isinstance(frame, bytes) else _parse(frame)
        match reply:
            case SetDevice() | GetDevice() if self._devices is None:
                raise _BrokenProtocolError(f"{reply.type} to a node without devices")
            case SetDevice() as asked:
                self._serve(self._set(connection, asked))
            case GetDevice() as asked:
                self._serve(self._get(connection, asked))
            case SetupStart() | SetupAnswer() | SetupCancel():
                self._take_setup(reply, connection)
            case Announce(sample_rate=rate) if self._announcement is None:
                self._announcement = asyncio.Queue()
                self._announcing = asyncio.create_task(self._announce(self._announcement, rate))
            case AnnounceEnd() if self._announcement is not None:
                self._end_announcement()
            case bytes() if self._announcement is not None:
                self._announcement.put_nowait(reply)
            case Announce():
                raise _BrokenProtocolError("announce before announce_end")
            case _ if self._replies is None:
                raise _BrokenProtocolError(f"{_named(reply)} outside a turn")
            case _:
                self._replies.put_nowait(reply)

    def _take_setup(
        self, request: SetupStart | SetupAnswer | SetupCancel, connection: ClientConnection
    ) -> None:
        if self._setup is None:
            raise _BrokenProtocolError(f"{request.type} to a node without setup")
        match request:
            case SetupStart() as start:
                self._setup.start(start, partial(_send_setup, connection))
            case SetupAnswer() as answer:
                self._setup.answer(answer)
            case SetupCancel(flow=flow):
                self._setup.cancel(flow)

    async def refresh(self) -> None:
        """Tells the hub anew what this node sets up and reaches, as after a setup."""
        if (connection := self._connection) is None:
            return
        with suppress(ConnectionClosed):
            if self._setup is not None:
                await connection.send(self._setup.setups().model_dump_json())
        if self._devices is not None:
            await self._report(connection, self._devices)

    @staticmethod
    async def _report(connection: ClientConnection, devices: DeviceDriver) -> None:
        """A driver may ask its vendor's cloud first; turns go on meanwhile."""
        found = await devices.devices()
        with suppress(ConnectionClosed):
            await connection.send(Devices(devices=tuple(found)).model_dump_json())

    async def _set(self, connection: ClientConnection, asked: SetDevice) -> None:
        """Answers with `device_set` once the device reports the state, or failed to."""
        assert self._devices is not None  # noqa: S101 - _route checked
        error: Literal["unreachable"] | None = None
        try:
            await self._devices.set(asked.device, asked.state)
        except DeviceUnreachableError as unreachable:
            log.info("%s: unreachable: %s", asked.device, unreachable)
            error = "unreachable"
        with suppress(ConnectionClosed):
            await connection.send(DeviceSet(request=asked.request, error=error).model_dump_json())

    async def _get(self, connection: ClientConnection, asked: GetDevice) -> None:
        """Answers with `device_got` once the device reports its state, or failed to."""
        assert self._devices is not None  # noqa: S101 - _route checked
        try:
            answer = DeviceGot(request=asked.request, state=await self._devices.state(asked.device))
        except DeviceUnreachableError as unreachable:
            log.info("%s: unreachable: %s", asked.device, unreachable)
            answer = DeviceGot(request=asked.request, error="unreachable")
        with suppress(ConnectionClosed):
            await connection.send(answer.model_dump_json())

    def _serve(self, request: Coroutine[None, None, None]) -> None:
        """Meanwhile, turns go on."""
        task = asyncio.create_task(request)
        self._serving.add(task)
        task.add_done_callback(self._serving.discard)

    async def _announce(self, audio: asyncio.Queue[bytes | None], sample_rate: int) -> None:
        if self._speaker is None:
            async for _ in _drained(audio):
                pass
            return
        try:
            await self._speaker.play(_drained(audio), sample_rate)
        except Exception as error:
            _error(f"felix-node: the speaker failed: {error}")

    def _end_announcement(self) -> None:
        if self._announcement is not None:
            self._announcement.put_nowait(None)
            self._announcement = None

    def _unreachable(self, why: str, url: str | None = None) -> None:
        if not self._unreachable_said:
            at = f" at {url}" if url else ""
            _error(f"felix-node: hub unreachable{at}: {why}; retrying")
            self._unreachable_said = True

    def _abandon(self, connection: ClientConnection, code: CloseCode, reason: str) -> None:
        """Closes the connection, so no reply to a turn the node gave up can come later."""
        self._abandoned = True
        # A task of its own: closing waits for the hub, and a cancelled turn can't wait.
        closing = asyncio.get_running_loop().create_task(connection.close(code, reason))
        self._closing.add(closing)
        closing.add_done_callback(self._closing.discard)


class _Turn:
    """From `phrase_start` to `turn_end`, playing the answer as it arrives."""

    def __init__(
        self,
        connection: ClientConnection,
        start: PhraseStart,
        replies: asyncio.Queue[_Reply],
        speaker: Speaker,
    ) -> None:
        self._connection = connection
        self._start = start
        self._number = start.turn
        self._replies = replies
        self._speaker = speaker
        self._pong: asyncio.Future[float] | None = None
        self._phrase_ended = False
        self._phrase_sent: float | None = None
        """When `phrase_end` went: the wait for the answer counts from it."""
        self._first_audio: float | None = None
        self._audio: asyncio.Queue[bytes | None] | None = None
        self._playing: asyncio.Task[None] | None = None
        self._ended = False
        self._failed = False
        self._listen: float | None = None

    @property
    def late(self) -> str:
        """Why the turn timed out."""
        if self._pong and not self._pong.done():
            return f"no pong within {PONG_WITHIN:g} s"
        return f"the hub didn't answer within {ANSWER_WITHIN:g} s"

    async def run(self, phrase: AsyncIterable[bytes]) -> Ended:
        await self._send(self._start)
        self._pong = pong = asyncio.ensure_future(await self._connection.ping())
        pong.add_done_callback(_retrieved)
        sending = asyncio.create_task(self._send_phrase(phrase))
        try:
            await self._receive(pong, sending)
            if not sending.done():  # the hub ended the turn early; the phrase still needs its end
                sending.cancel()
                await asyncio.wait([sending])
                if not self._phrase_ended:
                    await self._send(PhraseEnd(turn=self._number))
            if self._playing:
                try:
                    await self._playing
                except Exception as error:
                    raise TurnError(f"the speaker failed: {error}") from error
        finally:
            # A lost link stops the answer; the next turn may start once the speaker has.
            tasks = [task for task in (sending, self._playing) if task]
            for task in tasks:
                task.cancel()
            await asyncio.wait(tasks)
        if self._failed:
            return Ended(Outcome.FAILED)
        if self._playing:
            return Ended(Outcome.ANSWERED, self._listen)
        return Ended(Outcome.NOTHING_HEARD)

    async def _receive(self, pong: asyncio.Future[float], sending: asyncio.Task[None]) -> None:
        """Up to `turn_end`, within the deadlines for the pong and for each reply."""
        loop = asyncio.get_running_loop()
        pong_due: float | None = loop.time() + PONG_WITHIN
        answer_due: float | None = None
        getting = asyncio.ensure_future(self._replies.get())
        try:
            async with asyncio.timeout_at(pong_due) as deadline:
                while not self._ended:
                    waiting = {getting} | {f for f in (pong, sending) if not f.done()}
                    await asyncio.wait(waiting, return_when=asyncio.FIRST_COMPLETED)
                    if pong.done():
                        pong_due = None
                    if getting.done():
                        self._handle(getting.result())
                        getting = asyncio.ensure_future(self._replies.get())
                        if answer_due is not None:
                            answer_due = loop.time() + ANSWER_WITHIN
                    if sending.done() and answer_due is None:
                        sending.result()  # raises the phrase's own error, such as the detector's
                        answer_due = loop.time() + ANSWER_WITHIN
                    dues = [due for due in (pong_due, answer_due) if due is not None]
                    deadline.reschedule(min(dues, default=None))
        finally:
            getting.cancel()

    def _handle(self, reply: _Reply) -> None:
        match reply:
            case _Lost(why=why):
                raise HubUnreachableError(why)
            case bytes() if self._audio is not None:
                if self._first_audio is None:
                    self._first_audio = time.monotonic()
                    if self._phrase_sent is not None:  # else the hub cut the phrase short
                        waited = self._first_audio - self._phrase_sent
                        log.info("turn %d: first audio in %.2f s", self._number, waited)
                self._audio.put_nowait(reply)
            case Speak(turn=turn, sample_rate=rate) if turn == self._number and not self._audio:
                self._audio = asyncio.Queue()
                self._playing = asyncio.create_task(self._speaker.play(_drained(self._audio), rate))
            case TurnEnd(turn=turn, failed=failed, listen=listen) if turn == self._number:
                if self._audio:
                    self._audio.put_nowait(None)
                self._ended, self._failed, self._listen = True, failed, listen
            case _:
                raise _BrokenProtocolError(f"{_named(reply)} in turn {self._number}")

    async def _send_phrase(self, phrase: AsyncIterable[bytes]) -> None:
        async for chunk in phrase:
            await self._connection.send(chunk)
        self._phrase_ended = True  # before sending: a send that's cancelled has already written
        await self._send(PhraseEnd(turn=self._number))
        self._phrase_sent = time.monotonic()

    async def _send(self, message: PhraseStart | PhraseEnd) -> None:
        await self._connection.send(message.model_dump_json(exclude_none=True))


async def _send_setup(connection: ClientConnection, message: SetupStep | SetupEnd) -> None:
    await connection.send(message.model_dump_json())


def _parse(frame: str) -> HubMessage:
    try:
        return _messages.validate_json(frame)
    except ValidationError:
        raise _BrokenProtocolError(f"invalid message {frame[:60]!r}") from None


def _named(reply: _Reply) -> str:
    match reply:
        case bytes():
            return "audio"
        case _Lost():
            return "the end of the connection"
        case Speak() | TurnEnd():
            return f"{reply.type} {reply.turn}"
        case _:
            return reply.type


async def _drained(audio: asyncio.Queue[bytes | None]) -> AsyncIterator[bytes]:
    while (chunk := await audio.get()) is not None:
        yield chunk


def _retrieved(future: asyncio.Future[float]) -> None:
    """Marks a failed pong as seen: a lost link fails it, and the turn reports that instead."""
    if not future.cancelled():
        future.exception()


def _why(error: Exception) -> str:
    """Why connecting failed, as a user reads it."""
    if isinstance(error, TimeoutError):
        return "timed out"
    if isinstance(error, ConnectionRefusedError):
        return "connection refused"  # asyncio words it "connect call failed"
    message = (error.strerror if isinstance(error, OSError) else None) or str(error)
    return message[:1].lower() + message[1:]


def _other_protocol(url: str) -> str:
    return f"the hub at {url} doesn't speak {SUBPROTOCOL}: update the hub and its nodes together"


def _body(error: InvalidStatus) -> str:
    """The reason the hub gave, as plain text."""
    return (error.response.body or b"").decode(errors="replace").strip() or "no reason given"


def _closed(connection: ClientConnection) -> str:
    """Why the connection closed, as a user reads it."""
    closed = connection.protocol.close_exc
    if closed.rcvd and closed.rcvd.reason:
        return closed.rcvd.reason
    if closed.rcvd and closed.rcvd.code == CloseCode.GOING_AWAY:
        return "the hub stopped"
    if closed.sent and closed.sent.reason:
        return closed.sent.reason
    return "the connection dropped"


def _say(line: str) -> None:
    sys.stdout.write(line + "\n")
    sys.stdout.flush()


def _error(line: str) -> None:
    sys.stderr.write(line + "\n")
