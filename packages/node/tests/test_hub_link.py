import asyncio
import logging
import re
from collections.abc import AsyncIterable, AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager, suppress
from http import HTTPStatus
from typing import Literal

import pytest
from pydantic import BaseModel, TypeAdapter
from websockets.asyncio.server import ServerConnection, serve
from websockets.exceptions import ConnectionClosed
from websockets.frames import CloseCode
from websockets.http11 import Request, Response
from websockets.typing import Subprotocol

from felix_node.adapters import hub_link
from felix_node.adapters.hub_link import HubLink, HubRefusedError, JoinError, join
from felix_node.application.talk import Ended, HubUnreachableError, Outcome, TurnError
from felix_protocol import (
    SUBPROTOCOL,
    Announce,
    AnnounceEnd,
    Capability,
    Device,
    DeviceGot,
    DeviceKind,
    Devices,
    DeviceSet,
    DeviceState,
    GetDevice,
    Hello,
    ListenEnd,
    NodeMessage,
    PhraseEnd,
    PhraseStart,
    SetDevice,
    SetupAnswer,
    SetupEnd,
    SetupForm,
    SetupInfo,
    Setups,
    SetupStart,
    SetupStep,
    Speak,
    TurnEnd,
    Wake,
    Welcome,
)
from felix_runtime.config import load
from felix_runtime.setup import SetupRunner
from felix_runtime.state import HubKey
from felix_sdk import DeviceUnreachableError, Plugin, Setup, SetupDone, SetupField

AUDIO = b"\x01\x00" * 1600
TOKEN = "the node's token"
from_node = TypeAdapter[NodeMessage](NodeMessage)

type Script = Callable[[ServerConnection, NodeMessage], Awaitable[None]]


async def answers(connection: ServerConnection, message: NodeMessage) -> None:
    """As a hub does: the answer's audio once the phrase ends."""
    if isinstance(message, PhraseEnd):
        await connection.send(Speak(turn=message.turn, sample_rate=24_000).model_dump_json())
        await connection.send(b"answer")
        await connection.send(TurnEnd(turn=message.turn).model_dump_json())


class Hub:
    """Takes nodes that show `token`, then follows `script` for each message a node sends;
    notes what it got."""

    def __init__(self, script: Script = answers, subprotocol: str = SUBPROTOCOL) -> None:
        self.script = script
        self.subprotocol = subprotocol
        self.token = TOKEN
        self.hellos: list[Hello] = []
        self.got: list[NodeMessage | bytes] = []
        self.text: list[str] = []
        """The messages as sent."""
        self.connections: list[ServerConnection] = []

    async def handle(self, connection: ServerConnection) -> None:
        with suppress(ConnectionClosed):  # nodes that drop the link are what's tested
            self.hellos.append(Hello.model_validate_json(await connection.recv()))
            self.connections.append(connection)
            async for frame in connection:
                message = frame if isinstance(frame, bytes) else from_node.validate_json(frame)
                self.got.append(message)
                if isinstance(frame, str):
                    self.text.append(frame)
                if not isinstance(message, bytes):
                    await self.script(connection, message)

    def admit(self, connection: ServerConnection, request: Request) -> Response | None:
        if request.headers.get("Authorization") == f"Bearer {self.token}":
            return None
        return connection.respond(HTTPStatus.UNAUTHORIZED, "unknown token\n")

    @asynccontextmanager
    async def serving(self, port: int = 0) -> AsyncIterator[int]:
        async with serve(
            self.handle,
            "127.0.0.1",
            port,
            process_request=self.admit,
            subprotocols=[Subprotocol(self.subprotocol)],
        ) as server:
            yield server.sockets[0].getsockname()[1]


class Proxy:
    """Between node and hub: `freeze` silences the links open now, without closing them."""

    def __init__(self, upstream: int) -> None:
        self.upstream = upstream
        self.frozen: set[asyncio.StreamWriter] = set()
        self.links: list[asyncio.StreamWriter] = []

    @asynccontextmanager
    async def serving(self) -> AsyncIterator[int]:
        server = await asyncio.start_server(self._connected, "127.0.0.1", 0)
        async with server:
            yield server.sockets[0].getsockname()[1]
            for writer in self.links:
                writer.transport.abort()

    def freeze(self) -> None:
        self.frozen.update(self.links)

    async def _connected(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        up_reader, up_writer = await asyncio.open_connection("127.0.0.1", self.upstream)
        self.links += [writer, up_writer]
        await asyncio.gather(self._pump(reader, up_writer), self._pump(up_reader, writer))

    async def _pump(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        while data := await reader.read(65536):
            if writer not in self.frozen:
                writer.write(data)
        writer.close()


class Speaker:
    def __init__(self, fails: Exception | None = None) -> None:
        self.fails = fails
        self.played: list[tuple[bytes, int]] = []
        self.started = asyncio.Event()
        self.stopped = asyncio.Event()

    async def play(self, audio: AsyncIterable[bytes], sample_rate: int) -> None:
        self.started.set()
        if self.fails:
            raise self.fails
        heard = b""
        try:
            async for chunk in audio:
                heard += chunk
        finally:
            self.stopped.set()
        self.played.append((heard, sample_rate))


async def phrase(*audio: bytes) -> AsyncIterator[bytes]:
    for chunk in audio:
        yield chunk


async def endless() -> AsyncIterator[bytes]:
    """A user who doesn't stop talking."""
    while True:
        yield AUDIO
        await asyncio.sleep(0.01)


@pytest.fixture(autouse=True)
def quick(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, seconds in [
        ("PONG_WITHIN", 0.2),
        ("ANSWER_WITHIN", 0.2),
        ("FIRST_RETRY", 0.01),
        ("LAST_RETRY", 0.05),
        ("CLOSE_WITHIN", 0.2),
    ]:
        monkeypatch.setattr(hub_link, name, seconds)


class Driver:
    """Reaches `LAMP`, unless `unreachable`, and lists it once `listed`; notes what it set."""

    def __init__(self, *, unreachable: bool = False) -> None:
        self.unreachable = unreachable
        self.listed = asyncio.Event()
        self.listed.set()
        self.sets: list[tuple[str, DeviceState]] = []

    async def devices(self) -> list[Device]:
        await self.listed.wait()
        return [LAMP]

    async def set(self, device: str, state: DeviceState) -> None:
        if self.unreachable:
            raise DeviceUnreachableError("no answer on the LAN")
        self.sets.append((device, state))

    async def state(self, device: str) -> DeviceState:  # noqa: ARG002 - it reaches one
        if self.unreachable:
            raise DeviceUnreachableError("no answer on the LAN")
        return DeviceState(on=True)


LAMP = Device(id="fake:lamp", name="Lamp", kind=DeviceKind.LIGHT)


@asynccontextmanager
async def linked(
    port: int,
    speaker: Speaker | None = None,
    devices: Driver | None = None,
    setup: SetupRunner | None = None,
) -> AsyncIterator[HubLink]:
    """A node linked to the hub at `port`, once it's online; announcements play on `speaker`."""
    hello = Hello(node="mac", capabilities=frozenset(Capability))
    link = HubLink(at(port), hello, speaker=speaker, devices=devices, setup=setup)
    running = asyncio.create_task(link.run())
    try:
        await until(lambda: link.online)
        yield link
    finally:
        running.cancel()
        await asyncio.wait([running])


def at(port: int) -> Callable[[], HubKey]:
    """Finds the hub at `port`, with the token it takes."""
    return lambda: HubKey(url=f"ws://127.0.0.1:{port}", token=TOKEN)


async def until(condition: Callable[[], bool]) -> None:
    while not condition():  # noqa: ASYNC110 - the link has no event for each state
        await asyncio.sleep(0.01)


def run[T](test: Callable[[], Awaitable[T]]) -> T:
    return asyncio.run(asyncio.wait_for(test(), timeout=5))


def test_a_phrase_goes_to_the_hub_and_its_answer_plays(capsys: pytest.CaptureFixture[str]) -> None:
    hub, speaker = Hub(), Speaker()

    async def talk() -> Ended:
        async with hub.serving() as port, linked(port) as link:
            return await link.turn(phrase(AUDIO, AUDIO), speaker)

    assert run(talk) == Ended(Outcome.ANSWERED)
    assert hub.hellos == [Hello(node="mac", capabilities=frozenset(Capability))]
    assert hub.got == [PhraseStart(turn=1), AUDIO, AUDIO, PhraseEnd(turn=1)]
    assert speaker.played == [(b"answer", 24_000)]
    assert capsys.readouterr().out.startswith("felix-node: connected to ws://127.0.0.1:")


def test_a_woken_phrase_tells_the_hub_what_woke_it() -> None:
    hub = Hub()
    wake = Wake(score=0.64, sure=False, spellings=("феликс",))

    async def talk() -> None:
        async with hub.serving() as port, linked(port) as link:
            await link.turn(phrase(AUDIO), Speaker(), wake=wake)
            await link.turn(phrase(AUDIO), Speaker())

    run(talk)
    starts = [frame for frame in hub.text if '"phrase_start"' in frame]
    assert [from_node.validate_json(frame) for frame in starts] == [
        PhraseStart(turn=1, wake=wake),
        PhraseStart(turn=2),
    ]
    assert "wake" not in starts[1], "after Enter, the field is absent"


async def listens(connection: ServerConnection, message: NodeMessage) -> None:
    """As a hub with an agent does: the answer, then 8 s for a follow-up."""
    if isinstance(message, PhraseEnd):
        await connection.send(Speak(turn=message.turn, sample_rate=24_000).model_dump_json())
        await connection.send(b"answer")
        await connection.send(TurnEnd(turn=message.turn, listen=8).model_dump_json())


def test_a_follow_up_says_so_and_its_answer_may_open_another_window() -> None:
    hub = Hub(listens)

    async def talk() -> Ended:
        async with hub.serving() as port, linked(port) as link:
            return await link.turn(phrase(AUDIO), Speaker(), follow_up=True)

    assert run(talk) == Ended(Outcome.ANSWERED, listen=8)
    assert hub.got[0] == PhraseStart(turn=1, follow_up=True)


def test_a_window_closed_in_silence_tells_the_hub_for_the_last_turn() -> None:
    hub = Hub(listens)

    async def talk() -> None:
        async with hub.serving() as port, linked(port) as link:
            await link.listened()  # no turn yet: nothing to say
            await link.turn(phrase(AUDIO), Speaker())
            await link.turn(phrase(AUDIO), Speaker(), follow_up=True)
            await link.listened()
            await until(lambda: isinstance(hub.got[-1], ListenEnd))

    run(talk)
    assert [m for m in hub.got if isinstance(m, ListenEnd)] == [ListenEnd(turn=2)]


def test_a_turn_logs_how_long_the_answer_took_to_start(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger=hub_link.__name__)
    hub = Hub()

    async def talk() -> None:
        async with hub.serving() as port, linked(port) as link:
            await link.turn(phrase(AUDIO), Speaker())

    run(talk)
    [line] = [
        record.getMessage() for record in caplog.records if "first audio" in record.getMessage()
    ]
    assert re.fullmatch(r"turn 1: first audio in 0\.\d\d s", line)


async def announce(connection: ServerConnection, *, end: bool = True) -> None:
    await connection.send(Announce(sample_rate=16_000).model_dump_json())
    await connection.send(b"timer")
    if end:
        await connection.send(AnnounceEnd().model_dump_json())


def test_an_announcement_plays_and_enter_waits_for_its_end() -> None:
    hub, speaker = Hub(), Speaker()

    async def announced() -> bool:
        async with hub.serving() as port, linked(port, speaker) as link:
            await until(lambda: bool(hub.connections))
            await announce(hub.connections[0], end=False)
            await speaker.started.wait()
            quieting = asyncio.create_task(link.quiet())
            await asyncio.sleep(0.05)
            waited = not quieting.done()
            await hub.connections[0].send(AnnounceEnd().model_dump_json())
            return waited and await quieting and not await link.quiet()

    assert run(announced) is True
    assert speaker.played == [(b"timer", 16_000)]


async def announces_meanwhile(connection: ServerConnection, message: NodeMessage) -> None:
    """The hub's announcement crosses the node's phrase_start on the wire."""
    if isinstance(message, PhraseStart):
        await announce(connection)
    await answers(connection, message)


def test_an_announcement_that_crosses_a_phrase_plays_and_the_turn_goes_on() -> None:
    hub, speaker = Hub(announces_meanwhile), Speaker()

    async def talk() -> Ended:
        async with hub.serving() as port, linked(port, speaker) as link:
            ended = await link.turn(phrase(AUDIO), speaker)
            await link.quiet()
            return ended

    assert run(talk) == Ended(Outcome.ANSWERED)
    assert sorted(speaker.played) == [(b"answer", 24_000), (b"timer", 16_000)]


def test_an_announcement_end_without_its_start_breaks_the_protocol(
    capsys: pytest.CaptureFixture[str],
) -> None:
    hub = Hub()

    async def ended() -> int | None:
        async with hub.serving() as port, linked(port):
            await until(lambda: bool(hub.connections))
            await hub.connections[0].send(AnnounceEnd().model_dump_json())
            await hub.connections[0].wait_closed()
            return hub.connections[0].close_code

    assert run(ended) == CloseCode.PROTOCOL_ERROR
    assert "the hub broke the protocol: announce_end outside a turn" in capsys.readouterr().err


def test_a_node_reports_its_devices_on_each_connection() -> None:
    hub = Hub()

    async def connect_twice() -> None:
        async with hub.serving() as port, linked(port, devices=Driver()) as link:
            await until(lambda: len(hub.got) == 1)
            await hub.connections[0].close()
            await until(lambda: len(hub.got) == 2 and link.online)

    run(connect_twice)
    assert hub.got == [Devices(devices=(LAMP,))] * 2


def test_turns_go_on_while_the_drivers_list_their_devices() -> None:
    hub, driver = Hub(), Driver()
    driver.listed.clear()

    async def talk() -> Ended:
        async with hub.serving() as port, linked(port, devices=driver) as link:
            ended = await link.turn(phrase(AUDIO), Speaker())
            driver.listed.set()
            await until(lambda: Devices(devices=(LAMP,)) in hub.got)
            return ended

    assert run(talk) == Ended(Outcome.ANSWERED)


@pytest.mark.parametrize(
    ("driver", "error"), [(Driver(), None), (Driver(unreachable=True), "unreachable")]
)
def test_a_node_sets_a_device_and_says_how_it_went(
    driver: Driver, error: Literal["unreachable"] | None
) -> None:
    hub = Hub()
    on = DeviceState(on=True)

    async def set_lamp() -> None:
        async with hub.serving() as port, linked(port, devices=driver):
            await until(lambda: bool(hub.got))
            await hub.connections[0].send(
                SetDevice(request=1, device=LAMP.id, state=on).model_dump_json()
            )
            await until(lambda: len(hub.got) == 2)

    run(set_lamp)
    assert hub.got[1] == DeviceSet(request=1, error=error)
    assert driver.sets == ([] if error else [(LAMP.id, on)])


@pytest.mark.parametrize(
    ("driver", "answer"),
    [
        (Driver(), DeviceGot(request=1, state=DeviceState(on=True))),
        (Driver(unreachable=True), DeviceGot(request=1, error="unreachable")),
    ],
)
def test_a_node_reads_a_device_or_says_why_not(driver: Driver, answer: DeviceGot) -> None:
    hub = Hub()

    async def read_lamp() -> None:
        async with hub.serving() as port, linked(port, devices=driver):
            await until(lambda: bool(hub.got))
            await hub.connections[0].send(GetDevice(request=1, device=LAMP.id).model_dump_json())
            await until(lambda: len(hub.got) == 2)

    run(read_lamp)
    assert hub.got[1] == answer


def test_set_device_to_a_node_without_devices_breaks_the_protocol(
    capsys: pytest.CaptureFixture[str],
) -> None:
    hub = Hub()

    async def set_lamp() -> int | None:
        async with hub.serving() as port, linked(port):
            await until(lambda: bool(hub.connections))
            on = DeviceState(on=True)
            await hub.connections[0].send(
                SetDevice(request=1, device=LAMP.id, state=on).model_dump_json()
            )
            await hub.connections[0].wait_closed()
            return hub.connections[0].close_code

    assert run(set_lamp) == CloseCode.PROTOCOL_ERROR
    assert "the hub broke the protocol: set_device to a node without devices" in (
        capsys.readouterr().err
    )


async def ends(connection: ServerConnection, message: NodeMessage) -> None:
    if isinstance(message, PhraseEnd):
        await connection.send(TurnEnd(turn=message.turn).model_dump_json())


async def fails_at_once(connection: ServerConnection, message: NodeMessage) -> None:
    if isinstance(message, PhraseStart):
        await connection.send(TurnEnd(turn=message.turn, failed=True).model_dump_json())


@pytest.mark.parametrize(
    ("script", "said", "outcome"),
    [(ends, phrase(AUDIO), Outcome.NOTHING_HEARD), (fails_at_once, endless(), Outcome.FAILED)],
    ids=["nothing heard", "failed mid-phrase"],
)
def test_a_turn_ends_when_the_hub_ends_it(
    script: Script, said: AsyncIterator[bytes], outcome: Outcome
) -> None:
    hub = Hub(script)

    async def talk() -> list[Ended]:
        async with hub.serving() as port, linked(port) as link:
            return [await link.turn(said, Speaker()), await link.turn(phrase(AUDIO), Speaker())]

    assert run(talk) == [Ended(outcome)] * 2
    assert [got for got in hub.got if isinstance(got, PhraseEnd)] == [
        PhraseEnd(turn=1),
        PhraseEnd(turn=2),
    ], "the phrase ends even when the hub ended the turn first"


def test_without_a_hub_a_turn_fails_at_once() -> None:
    link = HubLink(at(9), Hello(node="mac", capabilities=frozenset(Capability)))
    with pytest.raises(HubUnreachableError, match=r"^not connected$"):
        run(lambda: link.turn(phrase(AUDIO), Speaker()))


def test_the_node_retries_until_the_hub_is_up(capsys: pytest.CaptureFixture[str]) -> None:
    hub = Hub()

    async def wait_for_hub() -> None:
        async with hub.serving() as port:
            pass  # the port is free again, and nothing listens on it
        link = HubLink(at(port), Hello(node="mac", capabilities=frozenset()))
        running = asyncio.create_task(link.run())
        await asyncio.sleep(0.2)
        assert not link.online
        async with hub.serving(port):
            await until(lambda: link.online)
        running.cancel()

    run(wait_for_hub)
    out, err = capsys.readouterr()
    [unreachable, *_] = err.splitlines()
    assert unreachable.endswith(": connection refused; retrying")
    assert err.count("hub unreachable") == 1, "said once, not per attempt"
    assert "felix-node: connected to" in out


def test_without_a_hub_on_this_machine_the_node_waits_for_one(
    capsys: pytest.CaptureFixture[str],
) -> None:
    hub = Hub()
    found: list[HubKey] = []

    async def wait_for_hub() -> None:
        hello = Hello(node="mac", capabilities=frozenset())
        link = HubLink(lambda: found[0] if found else None, hello)
        running = asyncio.create_task(link.run())
        await asyncio.sleep(0.1)
        async with hub.serving() as port:
            found.append(at(port)())
            await until(lambda: link.online)
            running.cancel()
            await asyncio.wait([running])

    run(wait_for_hub)
    out, err = capsys.readouterr()
    assert err == (
        "felix-node: hub unreachable: no hub runs on this machine, and this node joined none;"
        " retrying\n"
    )
    assert "felix-node: connected to" in out


def test_a_refused_token_is_retried_as_a_restarted_hub_writes_its_new_one(
    capsys: pytest.CaptureFixture[str],
) -> None:
    hub = Hub()
    hub.token = "the new one"

    async def wait_for_token() -> None:
        async with hub.serving() as port:
            link = HubLink(at(port), Hello(node="mac", capabilities=frozenset()))
            running = asyncio.create_task(link.run())
            await asyncio.sleep(0.1)
            assert not link.online
            hub.token = TOKEN
            await until(lambda: link.online)
            running.cancel()

    run(wait_for_token)
    [unreachable] = capsys.readouterr().err.splitlines()
    assert re.fullmatch(
        r"felix-node: hub unreachable at ws://127\.0\.0\.1:\d+: "
        r"refused the token: unknown token; retrying",
        unreachable,
    )


def test_a_hub_of_another_protocol_version_stops_the_node() -> None:
    hub = Hub(subprotocol="felix.v2")

    async def connect() -> None:
        async with hub.serving() as port:
            link = HubLink(at(port), Hello(node="mac", capabilities=frozenset()))
            await link.run()

    with pytest.raises(HubRefusedError, match=r"doesn't speak felix.v1"):
        run(connect)


def test_another_node_by_the_same_name_stops_this_one() -> None:
    hub = Hub()

    async def taken() -> None:
        async with hub.serving() as port:
            link = HubLink(at(port), Hello(node="mac", capabilities=frozenset()))
            running = asyncio.create_task(link.run())
            await until(lambda: link.online)
            reason = "another node connected as mac; give one of them another name"
            await hub.connections[0].close(CloseCode.POLICY_VIOLATION, reason)
            await running

    with pytest.raises(HubRefusedError, match=r"^another node connected as mac; give one"):
        run(taken)


async def stops(connection: ServerConnection, message: NodeMessage) -> None:
    if isinstance(message, PhraseStart):
        await connection.close(CloseCode.GOING_AWAY)


async def hangs(connection: ServerConnection, message: NodeMessage) -> None:
    pass


async def misnumbers(connection: ServerConnection, message: NodeMessage) -> None:
    if isinstance(message, PhraseEnd):
        await connection.send(TurnEnd(turn=message.turn + 1).model_dump_json())


@pytest.mark.parametrize(
    ("script", "why"),
    [
        (stops, "the hub stopped"),
        (hangs, "the hub didn't answer within 0.2 s"),
        (misnumbers, "the hub broke the protocol: turn_end 2 in turn 1"),
    ],
)
def test_a_turn_the_hub_doesnt_finish_drops_the_link_and_the_node_reconnects(
    script: Script, why: str
) -> None:
    hub = Hub(script)

    async def talk() -> None:
        async with hub.serving() as port, linked(port) as link:
            with pytest.raises(HubUnreachableError, match=f"^{why}$"):
                await link.turn(phrase(AUDIO), Speaker())
            await until(lambda: len(hub.connections) == 2 and link.online)

    run(talk)


def test_a_link_that_dies_mid_phrase_is_noticed_while_the_user_talks() -> None:
    hub = Hub(hangs)

    async def talk() -> None:
        async with hub.serving() as port:
            proxy = Proxy(port)
            async with proxy.serving() as through, linked(through) as link:
                proxy.freeze()
                with pytest.raises(HubUnreachableError, match=r"^no pong within 0.2 s$"):
                    await link.turn(endless(), Speaker())

    run(talk)


def test_an_idle_link_that_dies_is_noticed_by_its_pings(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(hub_link, "PING_EVERY", 0.1)
    hub = Hub()

    async def idle() -> None:
        async with hub.serving() as port:
            proxy = Proxy(port)
            async with proxy.serving() as through, linked(through) as link:
                proxy.freeze()
                await until(lambda: not link.online)
                await until(lambda: link.online)

    run(idle)
    assert "felix-node: lost the hub: keepalive ping timeout; reconnecting\n" in (
        capsys.readouterr().err
    )


def test_a_link_lost_mid_answer_stops_the_speaker() -> None:
    async def speaks_then_stops(connection: ServerConnection, message: NodeMessage) -> None:
        if isinstance(message, PhraseEnd):
            await connection.send(Speak(turn=message.turn, sample_rate=24_000).model_dump_json())
            await connection.send(b"ans")
            await connection.close(CloseCode.GOING_AWAY)

    hub, speaker = Hub(speaks_then_stops), Speaker()

    async def talk() -> None:
        async with hub.serving() as port, linked(port) as link:
            with pytest.raises(HubUnreachableError, match=r"^the hub stopped$"):
                await link.turn(phrase(AUDIO), speaker)
            assert speaker.stopped.is_set()

    run(talk)
    assert speaker.played == [], "it stopped mid-answer"


def test_a_failing_speaker_fails_the_turn_but_keeps_the_link() -> None:
    hub = Hub()

    async def talk() -> tuple[bool, Ended]:
        async with hub.serving() as port, linked(port) as link:
            with pytest.raises(TurnError, match=r"^the speaker failed: no output device$"):
                await link.turn(phrase(AUDIO), Speaker(fails=OSError("no output device")))
            return link.online, await link.turn(phrase(AUDIO), Speaker())

    assert run(talk) == (True, Ended(Outcome.ANSWERED))
    assert len(hub.connections) == 1


CODE = "7KQ2-M9XD"
KITCHEN = Hello(node="kitchen", capabilities=frozenset(Capability))


async def welcomes(connection: ServerConnection) -> None:
    await connection.send(Welcome(token=TOKEN).model_dump_json())
    await connection.close(CloseCode.NORMAL_CLOSURE, "joined")


async def spent(connection: ServerConnection) -> None:
    await connection.close(CloseCode.POLICY_VIOLATION, "the invite was used or expired")


async def silent(connection: ServerConnection) -> None:
    await connection.wait_closed()


@asynccontextmanager
async def inviting(greet: Callable[[ServerConnection], Awaitable[None]]) -> AsyncIterator[str]:
    """A hub that takes `CODE`, and greets the node that says hello; yields its URL."""
    hellos: list[Hello] = []

    async def handle(connection: ServerConnection) -> None:
        with suppress(ConnectionClosed):
            hellos.append(Hello.model_validate_json(await connection.recv()))
            await greet(connection)

    def admit(connection: ServerConnection, request: Request) -> Response | None:
        if request.headers.get("Authorization") == f"Bearer {CODE}":
            return None
        return connection.respond(HTTPStatus.UNAUTHORIZED, "unknown token\n")

    async with serve(
        handle, "127.0.0.1", 0, process_request=admit, subprotocols=[Subprotocol(SUBPROTOCOL)]
    ) as server:
        yield f"ws://127.0.0.1:{server.sockets[0].getsockname()[1]}"
    assert hellos in ([], [KITCHEN])


def joining(greet: Callable[[ServerConnection], Awaitable[None]], code: str = CODE) -> str:
    async def main() -> str:
        async with inviting(greet) as url:
            return await join(url, code, KITCHEN)

    return run(main)


def test_joining_trades_the_invite_for_the_nodes_token() -> None:
    assert joining(welcomes) == TOKEN


@pytest.mark.parametrize(
    ("greet", "code", "why"),
    [
        (welcomes, "WRONG-ONE", r"refused the code: mistyped, used or expired; run felix invite"),
        (spent, CODE, r"refused: the invite was used or expired$"),
        (silent, CODE, r"sent no welcome within 0\.2 s$"),
    ],
)
def test_joining_says_why_the_hub_didnt_welcome_the_node(
    greet: Callable[[ServerConnection], Awaitable[None]], code: str, why: str
) -> None:
    with pytest.raises(JoinError, match=rf"^the hub at ws://127\.0\.0\.1:\d+ {why}"):
        joining(greet, code)


@pytest.mark.parametrize(
    ("url", "why"),
    [
        ("http://127.0.0.1:1", "http://127.0.0.1:1 isn't a ws:// or wss:// URL"),
        ("ws://127.0.0.1:1", "can't reach the hub at ws://127.0.0.1:1: connection refused"),
    ],
)
def test_joining_names_a_hub_it_cant_reach(url: str, why: str) -> None:
    with pytest.raises(JoinError, match=f"^{re.escape(why)}$"):
        run(lambda: join(url, CODE, KITCHEN))


def test_a_joined_hub_that_refuses_the_token_stops_the_node() -> None:
    hub = Hub()
    hub.token = "another node's"

    async def removed() -> None:
        async with hub.serving() as port:
            await HubLink(at(port), KITCHEN, joined=True).run()

    with pytest.raises(
        HubRefusedError,
        match=r"^the hub at ws://127\.0\.0\.1:\d+ refused this node: unknown token;"
        r" to join it again, run felix invite on the hub$",
    ):
        run(removed)


USER_CODE = SetupField(name="code", label="User code")


def tuya(started: list[str] | None = None) -> SetupRunner:
    """Sets tuya up on mac by a user code; notes each plugin started anew after it."""
    plugin = Plugin("tuya")

    @plugin.setup
    async def link(setup: Setup) -> SetupDone:
        answer = await setup.form(USER_CODE)
        return SetupDone(text=f"Linked {answer['code']}")

    class Tables(BaseModel):
        pass

    async def started_anew(name: str) -> None:
        if started is not None:
            started.append(name)

    _, config = load([plugin], {}, {}, role="node", tables=Tables)
    return SetupRunner([plugin], config, node="mac", after=started_anew)


def test_a_node_lists_its_flows_after_hello_and_runs_one_the_hub_starts() -> None:
    hub, started = Hub(), list[str]()

    async def set_up() -> None:
        async with hub.serving() as port, linked(port, setup=tuya(started)) as link:
            await until(lambda: bool(hub.got))
            connection = hub.connections[0]
            await connection.send(SetupStart(flow="1", plugin="tuya").model_dump_json())
            await until(lambda: len(hub.got) == 2)
            answer = SetupAnswer(flow="1", values={"code": "ab12cd"})
            await connection.send(answer.model_dump_json())
            await until(lambda: started == ["tuya"])
            await link.refresh()
            await until(lambda: len(hub.got) == 4)

    run(set_up)
    listed = Setups(setups=(SetupInfo(plugin="tuya", node="mac"),))
    assert hub.got == [
        listed,
        SetupStep(flow="1", step=SetupForm(fields=(USER_CODE,))),
        SetupEnd(flow="1", step=SetupDone(text="Linked ab12cd")),
        listed,
    ]


def test_a_lost_link_cancels_the_flows_it_started() -> None:
    hub, started = Hub(), list[str]()

    async def drop() -> None:
        async with hub.serving() as port, linked(port, setup=tuya(started)) as link:
            await until(lambda: bool(hub.got))
            connection = hub.connections[0]
            await connection.send(SetupStart(flow="1", plugin="tuya").model_dump_json())
            await until(lambda: len(hub.got) == 2)
            await connection.close()
            await until(lambda: len(hub.connections) == 2 and link.online)
            answer = SetupAnswer(flow="1", values={"code": "ab12cd"})
            await hub.connections[1].send(answer.model_dump_json())
            await asyncio.sleep(0.05)

    run(drop)
    assert started == []
    assert not any(isinstance(message, SetupEnd) for message in hub.got)


def test_setup_start_to_a_node_without_setup_breaks_the_protocol(
    capsys: pytest.CaptureFixture[str],
) -> None:
    hub = Hub()

    async def start() -> int | None:
        async with hub.serving() as port, linked(port):
            await until(lambda: bool(hub.connections))
            connection = hub.connections[0]
            await connection.send(SetupStart(flow="1", plugin="tuya").model_dump_json())
            await connection.wait_closed()
            return connection.close_code

    assert run(start) == CloseCode.PROTOCOL_ERROR
    assert "setup_start to a node without setup" in capsys.readouterr().err
