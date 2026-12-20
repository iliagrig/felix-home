"""Nodes connect here: their phrases come in, the answers' and announcements' audio goes out.
Admin interfaces connect here too, to set plugins up, and browsers get the dashboard's page.

See docs/architecture/node.md#protocol, docs/architecture/setup.md and
docs/architecture/dashboard.md.
"""

import asyncio
import logging
import sys
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager, suppress
from datetime import UTC, datetime
from http import HTTPStatus
from typing import Final, NamedTuple
from urllib.parse import parse_qsl, urlsplit
from weakref import WeakKeyDictionary

from pydantic import TypeAdapter, ValidationError
from websockets.asyncio.server import ServerConnection, serve
from websockets.datastructures import Headers
from websockets.exceptions import ConnectionClosed
from websockets.frames import CloseCode
from websockets.http11 import Request, Response
from websockets.typing import Subprotocol

from felix_hub.adapters.browser_cookie import browser_name, cookie_token, same_origin, set_cookie
from felix_hub.adapters.dashboard_files import DashboardFiles, respond
from felix_hub.application.access import (
    PAIR_FOR,
    Access,
    Admission,
    AsBrowser,
    AsNode,
    Invited,
    InviteGoneError,
    OnThisMachine,
    PairingGoneError,
)
from felix_hub.application.assistant import Answer
from felix_hub.application.home import Registry
from felix_hub.application.music import HubMusic
from felix_hub.application.setup import SetupRelay
from felix_hub.application.voice import Voice, VoiceError, addressed, named
from felix_protocol import (
    ADMIN_SUBPROTOCOL,
    CALLBACK_PATH,
    LARGEST_FRAME,
    LONGEST_PHRASE,
    PAIR_HEADER,
    PAIR_PATH,
    SAMPLE_RATE,
    SUBPROTOCOL,
    Actor,
    AdminReport,
    AdminRequest,
    Announce,
    AnnounceEnd,
    BrowserInfo,
    BrowserRemove,
    Browsers,
    Capability,
    DeviceGot,
    Devices,
    DeviceSet,
    DeviceState,
    GetDevice,
    Hello,
    ListenEnd,
    NodeInfo,
    NodeMessage,
    Nodes,
    Pairing,
    PairStart,
    PhraseEnd,
    PhraseStart,
    SetDevice,
    SetupAnswer,
    SetupCancel,
    SetupEnd,
    Setups,
    SetupStart,
    SetupStep,
    Speak,
    TurnEnd,
    Wake,
    Welcome,
)
from felix_runtime.state import StateError
from felix_sdk import DeviceUnreachableError, Transcript

log = logging.getLogger(__name__)

PING_EVERY: Final = 10.0
"""Seconds; a pong takes as long at most, so a silent drop is noticed within twice that."""
HELLO_WITHIN: Final = 5.0
RECHECK_EVERY: Final = 10.0
"""Seconds between checks of the connected nodes' tokens: a removed node is dropped within it."""
CLOSE_WITHIN: Final = 2.0
"""Seconds for a closing handshake: a dead link never completes one."""
LONGEST_REASON: Final = 123
"""Bytes of a close reason, as WebSocket allows."""
LISTEN: Final = 8.0
"""Seconds a node hears the room once an answer has played: speech within them is a follow-up."""
LISTEN_END_WITHIN: Final = 30.0
"""For a node that never sends `listen_end`, an older one: after this long, its window counts as
closed."""

_messages: Final = TypeAdapter[NodeMessage](NodeMessage)
_requests: Final = TypeAdapter[AdminRequest](AdminRequest)
_ANSWERS: Final = {"device_set": "set_device", "device_got": "get_device"}
"""What each answer answers."""


class ProtocolError(Exception):
    """The node broke the protocol; the message says how."""


class NodeServer:
    def __init__(  # noqa: PLR0913, PLR0917 - the voice, access, then the hub's parts it serves
        self,
        voice: Voice,
        access: Access,
        home: Registry | None = None,
        setup: SetupRelay | None = None,
        music: HubMusic | None = None,
        pages: DashboardFiles | None = None,
    ) -> None:
        """`home` learns the devices of nodes that reach some; `setup` relays setup flows;
        `music` plays lower on a node while it talks; `pages` are the dashboard's."""
        self._voice = voice
        self._access = access
        self._home = home or Registry()
        self._setup = setup or SetupRelay()
        self._music = music or HubMusic()
        self._pages = pages or DashboardFiles()
        self._nodes: dict[str, ServerConnection] = {}
        self._sessions: dict[str, _Session] = {}
        self._arrived = asyncio.Condition()
        """Notified as each node connects."""
        self._admitted: WeakKeyDictionary[ServerConnection, Admission] = WeakKeyDictionary()
        """From the handshake until `hello` names the node."""
        self._joined: dict[ServerConnection, tuple[str, str | None]] = {}
        """The name and token of each node connected with the token it got by joining."""
        self._presence: dict[str, tuple[bool, datetime]] = {}
        """Each node seen since the hub started: online or not, and since when."""
        self._admins: dict[ServerConnection, _AdminSession] = {}
        self._paired: dict[ServerConnection, tuple[int, str]] = {}
        """The id and token of each browser connected as an admin."""
        self._browsers_known: frozenset[int] = frozenset()
        self._closing: set[asyncio.Task[None]] = set()

    @asynccontextmanager
    async def serving(self, host: str, port: int) -> AsyncIterator[str]:
        """Accepts nodes while open; yields the URL they connect to."""
        async with serve(
            self._connected,
            host,
            port,
            process_request=self._admit,
            subprotocols=[Subprotocol(SUBPROTOCOL), Subprotocol(ADMIN_SUBPROTOCOL)],
            compression=None,
            ping_interval=PING_EVERY,
            ping_timeout=PING_EVERY,
            close_timeout=CLOSE_WITHIN,
            max_size=LARGEST_FRAME,
        ) as server:
            host, port = server.sockets[0].getsockname()[:2]
            rechecking = asyncio.create_task(self._drop_revoked())
            try:
                yield f"ws://[{host}]:{port}" if ":" in host else f"ws://{host}:{port}"
            finally:
                rechecking.cancel()

    async def announce(self, node: str, answer: Answer, *, within: float) -> bool:
        """Says `answer` on `node` between its turns; False if it doesn't get there within
        `within` seconds or plays no audio. See docs/architecture/jobs.md."""
        try:
            async with asyncio.timeout(within):
                session = await self._session(node)
                await session.between_turns()
        except TimeoutError:
            return False
        try:
            said = await session.announce(answer)
        except ConnectionClosed:
            return False
        except VoiceError as error:
            _error(f"{node}: can't announce: {error}")
            return False
        if said:
            _say(f"{node} < {answer.said}")
        return said

    @property
    def connected(self) -> frozenset[str]:
        return frozenset(self._sessions)

    async def any_connected(self, *, within: float) -> bool:
        """True once a node is connected; False if none is within `within` seconds."""
        try:
            async with asyncio.timeout(within), self._arrived:
                await self._arrived.wait_for(lambda: bool(self._sessions))
        except TimeoutError:
            return False
        return True

    async def _session(self, node: str) -> _Session:
        async with self._arrived:
            await self._arrived.wait_for(lambda: node in self._sessions)
            return self._sessions[node]

    def _admit(self, connection: ServerConnection, request: Request) -> Response | None:
        """Turns a node away before the WebSocket opens unless its token admits it; an admin,
        unless it shows the local token or a paired browser's cookie. Answers a browser's
        requests for pages."""
        if not _upgrading(request.headers):
            return self._browse(connection, request)
        token = _token(request.headers)
        admission = self._access.admit(token)
        if _offers(request.headers) == {ADMIN_SUBPROTOCOL}:
            return self._admit_admin(connection, request.headers, admission)
        if admission is not None:
            self._admitted[connection] = admission
            return None
        why = "no token" if token is None else "unknown token"
        # Scanners find every new hostname: only a node's own attempt is worth a line.
        level = logging.INFO if _offers_ours(request.headers) else logging.DEBUG
        log.log(level, "felix: refused %s: %s", _client(connection, request.headers), why)
        return connection.respond(HTTPStatus.UNAUTHORIZED, f"{why}\n")

    def _browse(self, connection: ServerConnection, request: Request) -> Response:
        """A browser back from a login, pairing, or after the dashboard's page."""
        path = urlsplit(request.path)
        if path.path == CALLBACK_PATH:
            if self._setup.callback(dict(parse_qsl(path.query))):
                return connection.respond(HTTPStatus.OK, "Done: back to Felix.\n")
            return connection.respond(HTTPStatus.NOT_FOUND, "No login waits for this.\n")
        if path.path == PAIR_PATH:
            return self._pair(connection, request.headers)
        return self._pages.response(path.path, request.headers)

    def _admit_admin(
        self, connection: ServerConnection, headers: Headers, admission: Admission | None
    ) -> Response | None:
        """The local token, or a paired browser's cookie from the hub's own page."""
        if admission == OnThisMachine():
            self._admitted[connection] = admission
            return None
        browser = self._access.browser(cookie_token(headers))
        if browser is not None and same_origin(headers):
            self._admitted[connection] = browser
            return None
        if _token(headers) is not None:
            why = "only the hub's local token sets plugins up: run felix setup on its machine"
        elif browser is not None:
            why = "another site's page may not manage Felix"
        else:
            why = "pair this browser first: run felix dashboard on the hub's machine"
        log.info("felix: refused admin %s: %s", _client(connection, headers), why)
        return connection.respond(HTTPStatus.UNAUTHORIZED, f"{why}\n")

    def _pair(self, connection: ServerConnection, headers: Headers) -> Response:
        """Spends the code the page sends on a cookie for its browser."""
        name = browser_name(headers.get("User-Agent", ""))
        try:
            _, token = self._access.pair(headers.get(PAIR_HEADER, ""), name)
        except PairingGoneError as error:
            log.info("felix: refused pairing %s: %s", _client(connection, headers), error)
            why = f"{error}: run felix dashboard again\n".capitalize()
            return respond(HTTPStatus.UNAUTHORIZED, why.encode(), "text/plain; charset=utf-8")
        except StateError as error:
            _error(f"felix: can't pair {name}: {error}")
            return respond(HTTPStatus.SERVICE_UNAVAILABLE, b"", "text/plain")
        _say(f"{name} paired")
        response = respond(HTTPStatus.NO_CONTENT, b"", "text/plain")
        response.headers["Set-Cookie"] = set_cookie(token, headers)
        response.headers["Cache-Control"] = "no-store"
        self._tell_browsers()
        return response

    def nodes(self) -> Nodes:
        """Every node the hub knows: those joined, and those that connected since it started."""
        infos = []
        for name in sorted(set(self._access.joined()) | set(self._presence)):
            online, since = self._presence.get(name, (False, None))
            infos.append(NodeInfo(name=name, online=online, since=since))
        return Nodes(nodes=tuple(infos))

    def browsers(self, you: int | None = None) -> Browsers:
        """The paired browsers, `you` marked."""
        return Browsers(
            browsers=tuple(
                BrowserInfo(
                    id=browser,
                    name=paired.name,
                    paired=paired.paired,
                    seen=paired.seen,
                    you=browser == you,
                )
                for browser, paired in self._access.browsers().items()
            )
        )

    def pairing(self) -> Pairing:
        """A code for another browser, such as a phone."""
        return Pairing(code=self._access.pairing_code(), within=PAIR_FOR.total_seconds())

    def remove_browser(self, browser: int) -> None:
        """Revokes it and drops its connections at once."""
        if self._access.remove_browser(browser):
            _say(f"browser {browser} removed")
        for connection, (paired, _) in list(self._paired.items()):
            if paired == browser:
                del self._paired[connection]
                self._close_soon(connection, "this browser was removed: pair it again")
        self._tell_browsers()

    def _tell_nodes(self) -> None:
        if not self._admins:
            return
        try:
            report = self.nodes()
        except StateError as error:
            _error(f"felix: can't list the nodes: {error}")
            return
        for session in self._admins.values():
            session.post(report)

    def _tell_browsers(self) -> None:
        try:
            self._browsers_known = frozenset(self._access.browsers())
            for session in self._admins.values():
                session.post(self.browsers(session.browser))
        except StateError as error:
            _error(f"felix: can't list the browsers: {error}")

    async def _connected(self, connection: ServerConnection) -> None:
        if connection.subprotocol == ADMIN_SUBPROTOCOL:
            await self._administer(connection)
            return
        try:
            hello = await _hello(connection)
        except ProtocolError as error:
            _error(f"felix: {_peer(connection)}: protocol error: {error}")
            await _close(connection, CloseCode.PROTOCOL_ERROR, str(error))
            return
        except ConnectionClosed:
            return
        headers = connection.request.headers if connection.request else Headers()
        match self._admitted.pop(connection, None):
            case Invited() as invited:
                await self._join(connection, headers, invited, hello.node)
            case AsNode(name) if name != hello.node:
                why = f"this node joined as {name}; to be {hello.node}, it joins again"
                await _refuse(connection, headers, why)
            case None:
                await _refuse(connection, headers, "unknown token")
            case AsNode(name):
                self._joined[connection] = (name, _token(headers))
                await self._serve(connection, hello)
            case _:
                await self._serve(connection, hello)

    async def _administer(self, connection: ServerConnection) -> None:
        admission = self._admitted.pop(connection, None)
        browser = admission.id if isinstance(admission, AsBrowser) else None
        if browser is not None:
            self._paired[connection] = (browser, cookie_token(_headers(connection)) or "")
            with suppress(StateError):
                self._access.seen(browser)
        session = _AdminSession(connection, self._setup, self, browser)
        self._admins[connection] = session
        if browser is not None:
            self._tell_browsers()
        try:
            await session.run()
        finally:
            del self._admins[connection]
            self._paired.pop(connection, None)

    async def _join(
        self, connection: ServerConnection, headers: Headers, invited: Invited, name: str
    ) -> None:
        try:
            token = self._access.join(invited, name)
        except InviteGoneError as error:  # spent since the handshake
            await _refuse(connection, headers, str(error))
            return
        with suppress(ConnectionClosed):
            await connection.send(Welcome(token=token).model_dump_json())
            await connection.close(CloseCode.NORMAL_CLOSURE, "joined")
        _say(f"{name} joined")

    async def _serve(self, connection: ServerConnection, hello: Hello) -> None:
        name = hello.node
        if replaced := self._nodes.get(name):
            reason = f"another node connected as {name}; give one of them another name"
            self._close_soon(replaced, reason)
        self._nodes[name] = connection
        session = _Session(self._voice, hello, connection, self._home, self._setup, self._music)
        async with self._arrived:
            self._sessions[name] = session
            self._arrived.notify_all()
        _say(f"{name} connected")
        self._presence[name] = (True, datetime.now(UTC))
        self._tell_nodes()
        try:
            await session.run()
        finally:
            self._joined.pop(connection, None)
            if self._nodes.get(name) is connection:
                del self._nodes[name]
                del self._sessions[name]
                _say(f"{name} disconnected")
                self._presence[name] = (False, datetime.now(UTC))
                self._tell_nodes()

    async def _drop_revoked(self) -> None:
        """Closes the connections of nodes removed, or joined again elsewhere, since."""
        while True:
            await asyncio.sleep(RECHECK_EVERY)
            try:
                revoked = [
                    (connection, name)
                    for connection, (name, token) in self._joined.items()
                    if self._access.admit(token) != AsNode(name)
                ]
            except StateError as error:
                _error(f"felix: can't check the nodes' tokens: {error}")
                continue
            for connection, name in revoked:
                del self._joined[connection]
                _say(f"{name}'s token was revoked")
                reason = "the hub revoked this node's token; to join again, run felix invite"
                self._close_soon(connection, reason)
            self._drop_removed_browsers()

    def _drop_removed_browsers(self) -> None:
        """Closes browsers `felix browsers remove` revoked, and tells the admins of a change."""
        try:
            for connection, (browser, token) in list(self._paired.items()):
                if self._access.browser(token) != AsBrowser(browser):
                    del self._paired[connection]
                    self._close_soon(connection, "this browser was removed: pair it again")
            if frozenset(self._access.browsers()) != self._browsers_known:
                self._tell_browsers()
        except StateError as error:
            _error(f"felix: can't check the browsers' tokens: {error}")

    def _close_soon(self, connection: ServerConnection, reason: str) -> None:
        """In the background: a dead link would hold up the caller."""
        closing = asyncio.create_task(_close(connection, CloseCode.POLICY_VIOLATION, reason))
        self._closing.add(closing)
        closing.add_done_callback(self._closing.discard)


async def _hello(connection: ServerConnection) -> Hello:
    try:
        async with asyncio.timeout(HELLO_WITHIN):
            frame = await connection.recv()
    except TimeoutError:
        raise ProtocolError(f"no hello within {HELLO_WITHIN:g} s") from None
    if isinstance(frame, bytes):
        raise ProtocolError("audio before hello")
    message = _parse(frame)
    if not isinstance(message, Hello):
        raise ProtocolError(f"{message.type} before hello")
    return message


def _parse(frame: str | bytes) -> NodeMessage:
    if isinstance(frame, bytes):
        raise ProtocolError("audio outside a phrase")
    try:
        return _messages.validate_json(frame)
    except ValidationError as error:
        [first, *_] = error.errors()
        if first["type"] == "union_tag_invalid":
            raise ProtocolError(f"unknown message type {first['ctx']['tag']!r}") from None
        where = "".join(f"{part}: " for part in first["loc"][-1:])
        problem = first["msg"][:1].lower() + first["msg"][1:]
        raise ProtocolError(f"invalid message: {where}{problem}") from None


class _Phrase:
    """A phrase's audio, from the node to speech to text, up to the longest phrase."""

    def __init__(self, start: PhraseStart) -> None:
        self.turn = start.turn
        self.wake = start.wake
        self.follow_up = start.follow_up
        self._audio = asyncio.Queue[bytes | None]()
        self._room = int(LONGEST_PHRASE * SAMPLE_RATE) * 2
        self._ended: float | None = None

    @property
    def since_end(self) -> float:
        """Seconds since `phrase_end`, or since the cut-off: a turn's timings count from it."""
        now = time.monotonic()
        return now - (self._ended or now)

    def add(self, audio: bytes) -> None:
        if self._room > 0:
            self._audio.put_nowait(audio[: self._room])
            self._room -= len(audio)
            if self._room <= 0:
                self.end()

    def end(self) -> None:
        self._room = 0
        self._ended = self._ended or time.monotonic()
        self._audio.put_nowait(None)

    async def __aiter__(self) -> AsyncIterator[bytes]:
        while (chunk := await self._audio.get()) is not None:
            yield chunk


class _Pending(NamedTuple):
    asked: str
    """`set_device` or `get_device`."""
    answer: asyncio.Future[DeviceSet | DeviceGot]


class _Session:
    """One node's connection, from its hello on: one turn at a time; and its devices, which it
    sets and reads for the home, as a `DeviceLink`."""

    def __init__(  # noqa: PLR0913, PLR0917 - the node, then the hub's parts it reaches
        self,
        voice: Voice,
        hello: Hello,
        connection: ServerConnection,
        home: Registry,
        setup: SetupRelay,
        music: HubMusic,
    ) -> None:
        self._voice = voice
        self._music = music
        self._name = hello.node
        self._capabilities = hello.capabilities
        self._connection = connection
        self._home = home
        self._setup = setup
        self._posting: set[asyncio.Task[None]] = set()
        self._requests = 0
        self._pending: dict[int, _Pending] = {}
        """`set_device` and `get_device` requests by number, until their answer."""
        home.place(hello.node, hello.room)
        self._phrase: _Phrase | None = None
        self._turn: asyncio.Task[None] | None = None
        self._spellings: tuple[str, ...] = ()
        """Of the node's wake word, from its last wake: a follow-up may name it too."""
        self._speaking = asyncio.Lock()
        """Held while an answer or an announcement goes out: their audio mustn't mix."""
        self._window: tuple[int, asyncio.TimerHandle] | None = None
        """The turn whose window for a follow-up is open, and the clock that closes it if the
        node never says."""

    async def run(self) -> None:
        round_trips = asyncio.create_task(self._log_round_trips())
        try:
            async for frame in self._connection:
                self._received(frame)
        except ProtocolError as error:
            _error(f"{self._name}: protocol error: {error}")
            await _close(self._connection, CloseCode.PROTOCOL_ERROR, str(error))
        except ConnectionClosed:
            pass
        finally:
            round_trips.cancel()
            if self._turn:
                self._turn.cancel()  # stops speech to text and text to speech
            self._close_window()
            self._home.gone(self._name, self)
            self._setup.gone(self._name, self)
            for pending in self._pending.values():
                if not pending.answer.done():
                    gone = DeviceUnreachableError(f"{self._name} disconnected")
                    pending.answer.set_exception(gone)

    def _received(self, frame: str | bytes) -> None:
        if isinstance(frame, bytes) and self._phrase:
            self._phrase.add(frame)
            return
        match _parse(frame):
            case PhraseStart() as start:
                self._start(start)
            case PhraseEnd(turn=turn) if self._phrase and self._phrase.turn == turn:
                self._phrase.end()
                self._phrase = None
            case PhraseEnd(turn=turn):
                raise ProtocolError(f"phrase_end {turn} outside its phrase")
            case ListenEnd(turn=turn):
                self._listened(turn)
            case Hello():
                raise ProtocolError("hello twice")
            case Devices() if Capability.DEVICES not in self._capabilities:
                raise ProtocolError("devices without the devices capability")
            case Devices(devices=devices):
                self._home.report(self._name, devices, self)
                log.info("%s: reaches %d devices", self._name, len(devices))
            case DeviceSet() | DeviceGot() as answer:
                self._answered(answer)
            case Setups() | SetupStep() | SetupEnd() as report if (
                Capability.SETUP not in self._capabilities
            ):
                raise ProtocolError(f"{report.type} without the setup capability")
            case Setups() as setups:
                self._setup.reported(self._name, setups, self)
            case SetupStep() | SetupEnd() as report:
                self._setup.from_node(self._name, self, report)

    def post_setup(self, message: SetupStart | SetupAnswer | SetupCancel) -> None:
        """To the node, in the background: a lost link drops it, and the relay hears of it."""

        async def send() -> None:
            with suppress(ConnectionClosed):
                await self._connection.send(message.model_dump_json())

        task = asyncio.create_task(send())
        self._posting.add(task)
        task.add_done_callback(self._posting.discard)

    def _answered(self, answer: DeviceSet | DeviceGot) -> None:
        asked = _ANSWERS[answer.type]
        pending = self._pending.get(answer.request)
        if answer.request > self._requests or (pending and pending.asked != asked):
            raise ProtocolError(f"{answer.type} {answer.request} answers no {asked}")
        if pending is None:  # too late: the home gave up on it
            log.info("%s: %s %d answered late", self._name, asked, answer.request)
        elif not pending.answer.done():
            pending.answer.set_result(answer)

    async def set(self, device: str, state: DeviceState) -> None:
        """Through the node; raises DeviceUnreachableError."""
        answer = await self._ask(
            lambda request: SetDevice(request=request, device=device, state=state)
        )
        if answer.error is not None:
            raise DeviceUnreachableError(f"{self._name} says {answer.error}")

    async def state(self, device: str) -> DeviceState:
        """Through the node; raises DeviceUnreachableError."""
        match await self._ask(lambda request: GetDevice(request=request, device=device)):
            case DeviceGot(state=DeviceState() as state):
                return state
            case answer:
                raise DeviceUnreachableError(f"{self._name} says {answer.error}")

    async def _ask(self, message: Callable[[int], SetDevice | GetDevice]) -> DeviceSet | DeviceGot:
        self._requests += 1
        request = self._requests
        asked = message(request)
        loop = asyncio.get_running_loop()
        pending = self._pending[request] = _Pending(asked.type, loop.create_future())
        try:
            await self._connection.send(asked.model_dump_json())
            return await pending.answer
        except ConnectionClosed as closed:
            raise DeviceUnreachableError(f"{self._name} disconnected") from closed
        finally:
            del self._pending[request]

    def _start(self, start: PhraseStart) -> None:
        if Capability.AUDIO_IN not in self._capabilities:
            raise ProtocolError("phrase_start without audio_in")
        if self._phrase:
            raise ProtocolError(f"phrase_start {start.turn} before phrase_end")
        if self._turn and not self._turn.done():
            raise ProtocolError(f"phrase_start {start.turn} before turn_end")
        self._phrase = _Phrase(start)
        self._turn = asyncio.create_task(self._answer(self._phrase))

    async def _answer(self, phrase: _Phrase) -> None:
        failed = False
        listen = None
        try:
            async with self._music.lowered(self._name):
                self._close_window()  # this turn keeps the music low now
                if await self._answer_aloud(phrase):
                    listen = LISTEN
                    self._open_window(phrase.turn)
        except ConnectionClosed:
            return  # the session ends the turn
        except VoiceError as error:
            log.debug("%s: turn %d failed", self._name, phrase.turn, exc_info=error)
            _error(f"{self._name}: {error}")
            failed = True
        except Exception as error:
            log.exception("%s: turn %d crashed", self._name, phrase.turn)
            _error(f"{self._name}: the turn crashed: {error}")
            failed = True
        with suppress(ConnectionClosed):
            end = TurnEnd(turn=phrase.turn, failed=failed, listen=listen)
            await self._connection.send(end.model_dump_json(exclude_none=True))

    def _open_window(self, turn: int) -> None:
        """The music stays low while the node hears the room for a follow-up."""
        self._music.lower(self._name)
        closing = asyncio.get_running_loop().call_later(LISTEN_END_WITHIN, self._close_window)
        self._window = (turn, closing)

    def _listened(self, turn: int) -> None:
        if Capability.AUDIO_IN not in self._capabilities:
            raise ProtocolError("listen_end without audio_in")
        if self._window and self._window[0] == turn:
            self._close_window()
        else:
            log.debug("%s: listen_end %d after its window closed", self._name, turn)

    def _close_window(self) -> None:
        if self._window is None:
            return
        _, closing = self._window
        closing.cancel()
        self._window = None
        self._music.restore(self._name)

    async def _answer_aloud(self, phrase: _Phrase) -> bool:
        """Whether a follow-up may come: the answer was spoken, and an agent can judge one."""
        heard = await self._voice.hear(phrase)
        timings = [f"text in {phrase.since_end:.2f} s"]
        spoken = False
        transcript, follow_up = self._addressed(phrase, heard)
        if transcript is None and phrase.wake:
            self._drop(phrase.wake, heard.text)
        elif transcript and transcript.text:
            if not follow_up:  # else only once it's known to be for Felix
                _say(f"{self._name} > {transcript.text}")
            actor = Actor(node=self._name)
            answer = await self._voice.answer(transcript, actor=actor, follow_up=follow_up)
            if Capability.AUDIO_OUT in self._capabilities:
                first_sentence, first_audio = await self._speak(answer, phrase)
                spoken = first_audio is not None
                if first_sentence is not None:
                    timings.append(f"first sentence in {first_sentence:.2f} s")
                if first_audio is not None:
                    timings.append(f"first audio in {first_audio:.2f} s")
            else:
                await answer.text()
            if answer.ignored:
                self._ignore(transcript.text)
            else:
                if follow_up:
                    _say(f"{self._name} > {transcript.text}")
                _say(f"{self._name} < {answer.said}")
        else:
            _say(f"{self._name} > (nothing heard)")
        if round_trip := self._connection.latency:  # 0 until the first pong
            timings.append(f"round trip {round_trip * 1000:.0f} ms")
        log.info("%s: turn %d: %s", self._name, phrase.turn, ", ".join(timings))
        return spoken and self._voice.judges_follow_ups

    def _addressed(self, phrase: _Phrase, heard: Transcript) -> tuple[Transcript | None, bool]:
        """The words for Felix, None for a dropped wake; and whether they're a follow-up without
        the name, which only the agent can judge."""
        if phrase.wake:
            self._spellings = phrase.wake.spellings
            return (addressed(heard, phrase.wake) if heard.text else heard), False
        if phrase.follow_up and (after := named(heard, self._spellings)) is not None:
            return after, False
        return heard, phrase.follow_up

    async def between_turns(self) -> None:
        """Returns once no turn runs."""
        while self._turn and not self._turn.done():
            await asyncio.wait([self._turn])

    async def announce(self, answer: Answer) -> bool:
        """Sends the answer's audio as an announcement; False if this node plays no audio.

        A phrase may start meanwhile: its answer waits for the announcement's end.
        """
        if Capability.AUDIO_OUT not in self._capabilities:
            return False
        async with self._speaking, self._music.lowered(self._name):
            await self._connection.send(
                Announce(sample_rate=self._voice.sample_rate).model_dump_json()
            )
            try:
                async for chunk in self._voice.speak(answer):
                    await self._send_audio(chunk)
            finally:
                with suppress(ConnectionClosed):
                    await self._connection.send(AnnounceEnd().model_dump_json())
        return True

    def _drop(self, wake: Wake, heard: str) -> None:
        """A false alarm, most likely: its words stay out of the console."""
        word = wake.spellings[0].capitalize()
        log.info("%s: woke at %.2f, but nobody named %s: dropped", self._name, wake.score, word)
        log.debug("%s: the dropped wake heard %r", self._name, heard)

    def _ignore(self, heard: str) -> None:
        """Someone else's words: they stay out of the console."""
        log.info("%s: follow-up not for Felix: dropped", self._name)
        log.debug("%s: the dropped follow-up heard %r", self._name, heard)

    async def _speak(self, answer: Answer, phrase: _Phrase) -> tuple[float | None, float | None]:
        """Sends the answer's audio; returns when, after the phrase ended, its first sentence
        was written and its first audio went."""
        first_sentence = first_audio = None

        def ready(_: str) -> None:
            nonlocal first_sentence
            first_sentence = phrase.since_end if first_sentence is None else first_sentence

        async with self._speaking:
            async for chunk in self._voice.speak(answer, ready=ready):
                if first_audio is None:  # not before: an ignored follow-up says nothing
                    speak = Speak(turn=phrase.turn, sample_rate=self._voice.sample_rate)
                    await self._connection.send(speak.model_dump_json())
                await self._send_audio(chunk)
                first_audio = phrase.since_end if first_audio is None else first_audio
            return first_sentence, first_audio

    async def _send_audio(self, chunk: bytes) -> None:
        for start in range(0, len(chunk), LARGEST_FRAME):
            await self._connection.send(chunk[start : start + LARGEST_FRAME])

    async def _log_round_trips(self) -> None:
        while True:
            await asyncio.sleep(PING_EVERY)
            log.debug("%s: round trip %.0f ms", self._name, self._connection.latency * 1000)


class _AdminSession:
    """An admin interface's connection: it sees the rooms and browsers, starts setup flows,
    answers and cancels them, pairs and removes browsers."""

    def __init__(
        self,
        connection: ServerConnection,
        relay: SetupRelay,
        server: NodeServer,
        browser: int | None,
    ) -> None:
        """`browser`: the paired browser on the other end; None: `felix setup`."""
        self._connection = connection
        self._relay = relay
        self._server = server
        self.browser = browser
        self._outgoing = asyncio.Queue[str]()

    def post(self, message: AdminReport) -> None:
        self._outgoing.put_nowait(message.model_dump_json())

    async def run(self) -> None:
        writing = asyncio.create_task(self._write())
        try:
            self.post(self._relay.listing())
            self.post(self._server.nodes())
            self.post(self._server.browsers(self.browser))
            async for frame in self._connection:
                match _request(frame):
                    case SetupStart() as start:
                        self._relay.start(self, start)
                    case SetupAnswer() as answer:
                        self._relay.answer(self, answer)
                    case SetupCancel(flow=flow):
                        self._relay.cancel(self, flow)
                    case PairStart():
                        self.post(self._server.pairing())
                    case BrowserRemove(id=browser):
                        self._server.remove_browser(browser)
        except ProtocolError as error:
            _error(f"felix: admin {_peer(self._connection)}: protocol error: {error}")
            await _close(self._connection, CloseCode.PROTOCOL_ERROR, str(error))
        except StateError as error:
            _error(f"felix: admin {_peer(self._connection)}: {error}")
            await _close(self._connection, CloseCode.INTERNAL_ERROR, "the hub can't read its state")
        except ConnectionClosed:
            pass
        finally:
            self._relay.left(self)
            writing.cancel()

    async def _write(self) -> None:
        with suppress(ConnectionClosed):
            while True:
                await self._connection.send(await self._outgoing.get())


def _request(frame: str | bytes) -> AdminRequest:
    if isinstance(frame, bytes):
        raise ProtocolError("audio from an admin")
    try:
        return _requests.validate_json(frame)
    except ValidationError as error:
        raise ProtocolError(f"invalid message: {error.errors()[0]['msg']}") from None


async def _close(connection: ServerConnection, code: CloseCode, reason: str) -> None:
    shortened = reason.encode()[:LONGEST_REASON].decode(errors="ignore")
    await connection.close(code, shortened)


async def _refuse(connection: ServerConnection, headers: Headers, why: str) -> None:
    log.info("felix: refused %s: %s", _client(connection, headers), why)
    await _close(connection, CloseCode.POLICY_VIOLATION, why)


def _token(headers: Headers) -> str | None:
    scheme, _, token = headers.get("Authorization", "").partition(" ")
    if scheme.lower() != "bearer":
        return None
    return token.strip() or None


def _headers(connection: ServerConnection) -> Headers:
    return connection.request.headers if connection.request else Headers()


def _upgrading(headers: Headers) -> bool:
    """A WebSocket's handshake, not a page's request."""
    return headers.get("Upgrade", "").lower() == "websocket"


def _offers_ours(headers: Headers) -> bool:
    return SUBPROTOCOL in _offers(headers)


def _offers(headers: Headers) -> set[str]:
    """The subprotocols the client offers."""
    offered = ",".join(headers.get_all("Sec-WebSocket-Protocol"))
    return {part.strip() for part in offered.split(",") if part.strip()}


def _client(connection: ServerConnection, headers: Headers) -> str:
    """Who connected: behind a proxy, the address it forwards for."""
    forwarded = headers.get("X-Forwarded-For", "").rpartition(",")[2].strip()
    return forwarded or _peer(connection)


def _peer(connection: ServerConnection) -> str:
    host, port, *_ = connection.remote_address
    return f"[{host}]:{port}" if ":" in host else f"{host}:{port}"


def _say(line: str) -> None:
    # Flushed: a hub under a service manager writes to a pipe, which holds lines back.
    sys.stdout.write(line + "\n")
    sys.stdout.flush()


def _error(line: str) -> None:
    sys.stderr.write(line + "\n")
