import asyncio
import logging
import re
from collections.abc import AsyncIterable, AsyncIterator, Awaitable, Callable, Collection, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, NamedTuple
from urllib.parse import parse_qsl, urlsplit

import pytest
from pydantic import BaseModel, TypeAdapter
from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import InvalidStatus
from websockets.frames import CloseCode
from websockets.typing import Origin, Subprotocol

from felix_hub.adapters import node_server
from felix_hub.adapters.dashboard_files import DashboardFiles
from felix_hub.adapters.node_server import LISTEN, NodeServer
from felix_hub.adapters.state_files import StateFiles
from felix_hub.application.access import INVITE_FOR, PAIR_FOR, Access, Invited
from felix_hub.application.agent import Agent
from felix_hub.application.assistant import Answer, Assistant
from felix_hub.application.commands import CommandRegistry
from felix_hub.application.home import Registry
from felix_hub.application.intents import Intent
from felix_hub.application.jobs import InMemory, Jobs
from felix_hub.application.music import HubMusic
from felix_hub.application.replies import Arg, Replies
from felix_hub.application.setup import SetupRelay
from felix_hub.application.voice import Voice
from felix_protocol import (
    ADMIN_SUBPROTOCOL,
    LARGEST_FRAME,
    LONGEST_PHRASE,
    PAIR_HEADER,
    PAIR_PATH,
    SAMPLE_RATE,
    SUBPROTOCOL,
    Actor,
    AdminReport,
    Announce,
    AnnounceEnd,
    BrowserRemove,
    Browsers,
    Capability,
    Device,
    DeviceGot,
    DeviceKind,
    Devices,
    DeviceSet,
    DeviceState,
    GetDevice,
    Hello,
    HubMessage,
    ListenEnd,
    Nodes,
    Pairing,
    PairStart,
    PhraseEnd,
    PhraseStart,
    SetDevice,
    SetupAnswer,
    SetupCancel,
    SetupDone,
    SetupEnd,
    SetupFailed,
    SetupField,
    SetupForm,
    SetupInfo,
    Setups,
    SetupStart,
    SetupStep,
    SetupWait,
    Speak,
    Target,
    TurnEnd,
    Wake,
    Welcome,
)
from felix_runtime.config import load
from felix_runtime.setup import SetupRunner
from felix_runtime.state import directory
from felix_sdk import (
    DeviceFailure,
    LanguageModel,
    MusicRequest,
    MusicService,
    Playing,
    Plugin,
    Setup,
    ToolCall,
    Transcript,
    VolumeChange,
)
from felix_sdk.testing import FakeLanguageModel

SECOND = b"\x01\x00" * SAMPLE_RATE
TICK = Transcript("tick", "ru")
from_hub = TypeAdapter[HubMessage](HubMessage)


class Packs:
    languages = frozenset({"en", "ru"})

    def say(self, language: str, message: str, _: Mapping[str, Arg]) -> str:
        return f"{language} {message}"


class Tick:
    async def match(self, text: str, language: str) -> Intent | None:  # noqa: ARG002 - the port's signature
        return Intent("clock.tick") if text == "tick" else None


def assistant(model: LanguageModel | None = None) -> Assistant:
    """Knows «tick»; with a `model`, an agent answers the rest."""
    plugin = Plugin("clock")

    @plugin.command()
    async def tick() -> None:
        pass

    replies = Replies(Packs(), default="en", zone=None)
    jobs = Jobs(InMemory(), replies)
    commands = CommandRegistry(plugin.commands.values())
    agent = Agent(model, commands, jobs, zone=lambda: UTC) if model else None
    return Assistant(Tick(), commands, replies, jobs, agent=agent)


class Ears:
    """Hears `heard` in whatever audio; with `hangs`, never finishes, noting when it's stopped."""

    def __init__(self, heard: Transcript | Exception = TICK) -> None:
        self.heard = heard
        self.audio = b""
        self.hangs = False
        self.stopped = asyncio.Event()

    async def transcribe(self, audio: AsyncIterable[bytes], among: Collection[str]) -> Transcript:  # noqa: ARG002 - the port's signature
        try:
            self.audio = b"".join([chunk async for chunk in audio])
            if self.hangs:
                await asyncio.Event().wait()
        except asyncio.CancelledError:
            self.stopped.set()
            raise
        if isinstance(self.heard, Exception):
            raise self.heard
        return self.heard


class Mouth:
    """Speaks `chunks`, or each word of a text."""

    sample_rate = 24_000

    def __init__(self, *chunks: bytes) -> None:
        self.chunks = chunks

    async def synthesize(self, text: str, language: str) -> AsyncIterator[bytes]:
        for chunk in self.chunks or [f"{language}|{text}".encode()]:
            yield chunk


class Hub(NamedTuple):
    url: str
    token: str
    """The local one: it admits a node by any name."""
    access: Access
    server: NodeServer
    home: Registry
    setup: SetupRelay


def run[T](  # noqa: PLR0913 - the test, then the hub's parts it may swap
    test: Callable[[Hub], Awaitable[T]],
    ears: Ears | None = None,
    mouth: Mouth | None = None,
    *,
    model: LanguageModel | None = None,
    setup: SetupRunner | None = None,
    music: MusicService | None = None,
    pages: DashboardFiles | None = None,
) -> T:
    """`test` against a hub on a free port; with an agent on `model` if given, the hub's own
    setup flows run by `setup`, `music` playing, and `pages` served."""

    async def main() -> T:
        voice = Voice(assistant(model), ears or Ears(), mouth or Mouth())
        access = Access(StateFiles(directory()))
        home = Registry()
        relay = SetupRelay(setup)
        server = NodeServer(voice, access, home, relay, HubMusic(lambda: music), pages)
        async with server.serving("127.0.0.1", 0) as url:
            hub = Hub(url, access.local_token, access, server, home, relay)
            return await asyncio.wait_for(test(hub), timeout=5)

    return asyncio.run(main())


async def knock(hub: Hub, token: str | None, **options: Any) -> ClientConnection:
    """Opens the WebSocket as a node does, showing `token`."""
    headers = options.pop("additional_headers", {})
    if token:
        headers["Authorization"] = f"Bearer {token}"
    options.setdefault("subprotocols", [Subprotocol(SUBPROTOCOL)])
    return await connect(hub.url, additional_headers=headers, **options)


async def node(
    hub: Hub, name: str = "mac", capabilities: Collection[Capability] = tuple(Capability)
) -> ClientConnection:
    connection = await knock(hub, hub.token)
    await connection.send(Hello(node=name, capabilities=frozenset(capabilities)).model_dump_json())
    return connection


async def say(
    connection: ClientConnection, turn: int, *audio: bytes, follow_up: bool = False
) -> None:
    await connection.send(PhraseStart(turn=turn, follow_up=follow_up).model_dump_json())
    for chunk in audio:
        await connection.send(chunk)
    await connection.send(PhraseEnd(turn=turn).model_dump_json())


async def answer(connection: ClientConnection) -> list[HubMessage | bytes]:
    """What the hub sends, up to the end of the turn."""
    got: list[HubMessage | bytes] = []
    while not isinstance(got[-1:] and got[-1], TurnEnd):
        frame = await connection.recv()
        got.append(frame if isinstance(frame, bytes) else from_hub.validate_json(frame))
    return got


async def turn(
    hub: Hub, *audio: bytes, capabilities: Collection[Capability] = tuple(Capability)
) -> list[HubMessage | bytes]:
    async with await node(hub, capabilities=capabilities) as connection:
        await say(connection, 1, *audio)
        return await answer(connection)


async def closed(connection: ClientConnection) -> tuple[int | None, str | None]:
    await connection.wait_closed()
    return connection.close_code, connection.close_reason


def test_a_phrase_gets_its_answer_aloud(capsys: pytest.CaptureFixture[str]) -> None:
    ears = Ears()
    got = run(lambda hub: turn(hub, b"\x01\x00", b"\x02\x00"), ears)
    assert got == [Speak(turn=1, sample_rate=24_000), b"ru|ru done", TurnEnd(turn=1)]
    assert ears.audio == b"\x01\x00\x02\x00"
    assert capsys.readouterr() == (
        "mac connected\nmac > tick\nmac < ru done\nmac disconnected\n",
        "",
    )


async def woken(hub: Hub, wake: Wake) -> list[HubMessage | bytes]:
    async with await node(hub) as connection:
        await connection.send(PhraseStart(turn=1, wake=wake).model_dump_json())
        await connection.send(SECOND)
        await connection.send(PhraseEnd(turn=1).model_dump_json())
        return await answer(connection)


DOUBTFUL = Wake(score=0.64, sure=False, spellings=("феликс", "felix"))


def test_a_woken_phrase_reaches_the_assistant_without_the_name(
    capsys: pytest.CaptureFixture[str],
) -> None:
    got = run(lambda hub: woken(hub, DOUBTFUL), Ears(Transcript("Феликс, tick", "ru")))
    assert got == [Speak(turn=1, sample_rate=24_000), b"ru|ru done", TurnEnd(turn=1)]
    assert "mac > tick\n" in capsys.readouterr().out


def test_a_doubtful_wake_that_nobody_named_is_dropped_without_its_words(
    capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    got = run(lambda hub: woken(hub, DOUBTFUL), Ears(Transcript("Феникс сказал tick", "ru")))
    assert got == [TurnEnd(turn=1)]
    assert "tick" not in capsys.readouterr().out
    infos = [r.getMessage() for r in caplog.records if r.levelno == logging.INFO]
    assert "mac: woke at 0.64, but nobody named Феликс: dropped" in infos
    assert not [line for line in infos if "tick" in line]


def test_a_sure_wake_is_answered_even_if_the_name_is_misheard() -> None:
    sure = Wake(score=0.91, sure=True, spellings=("феликс",))
    got = run(lambda hub: woken(hub, sure))
    assert got[-2:] == [b"ru|ru done", TurnEnd(turn=1)]


async def followed_up(
    hub: Hub, ears: Ears, heard: str, wake: Wake | None = None
) -> tuple[list[HubMessage | bytes], list[HubMessage | bytes]]:
    """What the hub sends for a turn, then for a follow-up `heard` as given."""
    async with await node(hub) as connection:
        await connection.send(PhraseStart(turn=1, wake=wake).model_dump_json())
        await connection.send(SECOND)
        await connection.send(PhraseEnd(turn=1).model_dump_json())
        first = await answer(connection)
        ears.heard = Transcript(heard, "ru")
        await say(connection, 2, SECOND, follow_up=True)
        return first, await answer(connection)


def test_a_spoken_answer_lets_a_follow_up_come_without_the_name(
    capsys: pytest.CaptureFixture[str],
) -> None:
    ears = Ears()
    model = FakeLanguageModel([["Токио: 22:05."]])
    first, second = run(lambda hub: followed_up(hub, ears, "и в Токио"), ears, model=model)
    assert first[-1] == TurnEnd(turn=1, listen=LISTEN)
    assert second == [
        Speak(turn=2, sample_rate=24_000),
        "ru|Токио: 22:05".encode(),
        TurnEnd(turn=2, listen=LISTEN),
    ]
    assert model.asked[0].messages[-1].text.endswith("\nFollow-up: yes")
    assert "mac > и в Токио\nmac < Токио: 22:05.\n" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("ears", "capabilities"),
    [
        (Ears(Transcript("", None)), tuple(Capability)),
        (Ears(RuntimeError("invalid key")), tuple(Capability)),
        (Ears(), {Capability.AUDIO_IN}),
    ],
    ids=["nothing heard", "failed", "no audio out"],
)
def test_no_follow_up_can_come_without_a_spoken_answer(
    ears: Ears, capabilities: Collection[Capability]
) -> None:
    got = run(
        lambda hub: turn(hub, SECOND, capabilities=capabilities), ears, model=FakeLanguageModel([])
    )
    assert isinstance(end := got[-1], TurnEnd)
    assert end.listen is None


def test_a_follow_up_for_someone_else_ends_the_turn_without_a_word(
    capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    ears = Ears()
    model = FakeLanguageModel([[ToolCall("1", "ignore", {})]])
    _, second = run(lambda hub: followed_up(hub, ears, "Маша, одевайся"), ears, model=model)
    assert second == [TurnEnd(turn=2)]
    assert "Маша" not in capsys.readouterr().out
    infos = [r.getMessage() for r in caplog.records if r.levelno == logging.INFO]
    assert "mac: follow-up not for Felix: dropped" in infos
    assert not [line for line in infos if "Маша" in line]


def test_a_follow_up_that_names_felix_goes_the_usual_way() -> None:
    ears = Ears(Transcript("Феликс, tick", "ru"))
    model = FakeLanguageModel([])
    _, second = run(lambda hub: followed_up(hub, ears, "Феликс, tick", DOUBTFUL), ears, model=model)
    assert second == [
        Speak(turn=2, sample_rate=24_000),
        b"ru|ru done",
        TurnEnd(turn=2, listen=LISTEN),
    ]
    assert not model.asked, "the fast path answered"


def test_turns_follow_one_another() -> None:
    async def two(hub: Hub) -> list[list[HubMessage | bytes]]:
        async with await node(hub) as connection:
            await say(connection, 1, SECOND)
            first = await answer(connection)
            await say(connection, 2, SECOND)
            return [first, await answer(connection)]

    first, second = run(two)
    assert (first[-1], second[-1]) == (TurnEnd(turn=1), TurnEnd(turn=2))


def test_nothing_heard_ends_the_turn_without_audio(capsys: pytest.CaptureFixture[str]) -> None:
    assert run(lambda hub: turn(hub, SECOND), Ears(Transcript("", None))) == [TurnEnd(turn=1)]
    assert "mac > (nothing heard)\n" in capsys.readouterr().out


def test_a_failed_stage_fails_the_turn(capsys: pytest.CaptureFixture[str]) -> None:
    got = run(lambda hub: turn(hub, SECOND), Ears(RuntimeError("invalid key")))
    assert got == [TurnEnd(turn=1, failed=True)]
    assert capsys.readouterr().err == "mac: speech to text failed: invalid key\n"


def test_a_node_without_audio_out_gets_only_the_end_of_the_turn() -> None:
    got = run(lambda hub: turn(hub, SECOND, capabilities={Capability.AUDIO_IN}))
    assert got == [TurnEnd(turn=1)]


def test_large_audio_is_sent_in_frames_the_node_accepts() -> None:
    got = run(lambda hub: turn(hub, SECOND), mouth=Mouth(bytes(2 * LARGEST_FRAME + 2)))
    assert [len(frame) for frame in got[1:-1] if isinstance(frame, bytes)] == [
        LARGEST_FRAME,
        LARGEST_FRAME,
        2,
    ]


def test_speech_to_text_hears_at_most_the_longest_phrase() -> None:
    ears = Ears()
    seconds = int(LONGEST_PHRASE) + 2
    run(lambda hub: turn(hub, *[SECOND] * seconds), ears)
    assert len(ears.audio) == len(SECOND) * LONGEST_PHRASE


def timer() -> Answer:
    return Answer("timer is done", "en")  # even: Mouth's audio is whole samples


ANNOUNCED = [Announce(sample_rate=24_000), b"en|timer is done", AnnounceEnd()]


async def received(connection: ClientConnection, count: int) -> list[HubMessage | bytes]:
    frames = [await connection.recv() for _ in range(count)]
    return [
        frame if isinstance(frame, bytes) else from_hub.validate_json(frame) for frame in frames
    ]


def test_an_announcement_plays_on_its_node(capsys: pytest.CaptureFixture[str]) -> None:
    async def announce(hub: Hub) -> tuple[bool, list[HubMessage | bytes]]:
        async with await node(hub, "kitchen") as connection:
            said = await hub.server.announce("kitchen", timer(), within=1)
            return said, await received(connection, 3)

    assert run(announce) == (True, ANNOUNCED)
    assert "kitchen < timer is done\n" in capsys.readouterr().out


def test_an_announcement_waits_for_its_node_to_connect() -> None:
    async def announce(hub: Hub) -> tuple[bool, list[HubMessage | bytes]]:
        saying = asyncio.create_task(hub.server.announce("kitchen", timer(), within=1))
        await asyncio.sleep(0.05)
        async with await node(hub, "kitchen") as connection:
            return await saying, await received(connection, 3)

    assert run(announce) == (True, ANNOUNCED)


def test_an_announcement_whose_node_doesnt_come_is_not_said() -> None:
    async def announce(hub: Hub) -> bool:
        async with await node(hub, "bedroom"):
            return await hub.server.announce("kitchen", timer(), within=0.05)

    assert run(announce) is False


def test_the_hub_knows_which_nodes_are_connected() -> None:
    async def connect(hub: Hub) -> tuple[bool, frozenset[str], bool, frozenset[str]]:
        none, before = await hub.server.any_connected(within=0.05), hub.server.connected
        async with await node(hub, "kitchen"):
            return none, before, await hub.server.any_connected(within=1), hub.server.connected

    assert run(connect) == (False, frozenset(), True, frozenset({"kitchen"}))


def test_an_announcement_waits_for_the_turn_to_end() -> None:
    async def announce(hub: Hub) -> list[HubMessage | bytes]:
        async with await node(hub, "kitchen") as connection:
            await connection.send(PhraseStart(turn=1).model_dump_json())
            await asyncio.sleep(0.05)  # the turn is on
            saying = asyncio.create_task(hub.server.announce("kitchen", timer(), within=1))
            await asyncio.sleep(0.05)
            await connection.send(PhraseEnd(turn=1).model_dump_json())
            got = await answer(connection)
            await saying
            return got + await received(connection, 3)

    answered = [Speak(turn=1, sample_rate=24_000), b"ru|ru done", TurnEnd(turn=1)]
    assert run(announce) == [*answered, *ANNOUNCED]


class Speakers:
    """A music service that only notes each node's speaker lowered and restored."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    async def play(self, node: str, what: MusicRequest | None = None) -> Playing:
        raise NotImplementedError

    async def pause(self, node: str) -> None:
        raise NotImplementedError

    async def skip(self, node: str, by: int) -> Playing:
        raise NotImplementedError

    async def volume(self, node: str, change: VolumeChange) -> int:
        raise NotImplementedError

    async def playing(self, node: str) -> Playing | None:
        raise NotImplementedError

    async def duck(self, node: str) -> None:
        self.calls.append(f"duck {node}")

    async def unduck(self, node: str) -> None:
        self.calls.append(f"unduck {node}")


def test_music_plays_lower_on_a_node_while_it_talks() -> None:
    speakers = Speakers()

    async def talk(hub: Hub) -> None:
        got = await turn(hub, SECOND)
        assert isinstance(got[-1], TurnEnd)
        async with await node(hub, "kitchen") as connection:
            await hub.server.announce("kitchen", timer(), within=1)
            await received(connection, 3)
        await asyncio.sleep(0.01)

    run(talk, music=speakers)
    assert speakers.calls == ["duck mac", "unduck mac", "duck kitchen", "unduck kitchen"]


def test_music_stays_low_until_the_node_stops_listening() -> None:
    speakers = Speakers()

    async def talk(hub: Hub) -> list[str]:
        async with await node(hub) as connection:
            await say(connection, 1, SECOND)
            assert (await answer(connection))[-1] == TurnEnd(turn=1, listen=LISTEN)
            await say(connection, 2, SECOND, follow_up=True)
            assert (await answer(connection))[-1] == TurnEnd(turn=2, listen=LISTEN)
            await asyncio.sleep(0.01)
            low = list(speakers.calls)
            await connection.send(ListenEnd(turn=2).model_dump_json())
            await asyncio.sleep(0.01)
            return low

    assert run(talk, model=FakeLanguageModel([["Да."]]), music=speakers) == ["duck mac"]
    assert speakers.calls == ["duck mac", "unduck mac"]


def test_music_comes_back_when_the_link_drops_while_the_node_listens() -> None:
    speakers = Speakers()

    async def talk(hub: Hub) -> None:
        async with await node(hub) as connection:
            await say(connection, 1, SECOND)
            await answer(connection)
        await asyncio.sleep(0.05)

    run(talk, model=FakeLanguageModel([]), music=speakers)
    assert speakers.calls == ["duck mac", "unduck mac"]


def test_music_comes_back_without_listen_end_and_one_late_is_no_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("felix_hub.adapters.node_server.LISTEN_END_WITHIN", 0.05)
    speakers = Speakers()

    async def talk(hub: Hub) -> list[HubMessage | bytes]:
        async with await node(hub) as connection:
            await say(connection, 1, SECOND)
            await answer(connection)
            await asyncio.sleep(0.1)
            assert speakers.calls == ["duck mac", "unduck mac"]
            await connection.send(ListenEnd(turn=1).model_dump_json())
            await say(connection, 2, SECOND)
            return await answer(connection)

    assert run(talk, model=FakeLanguageModel([]), music=speakers)[-1] == TurnEnd(
        turn=2, listen=LISTEN
    )


def test_listen_end_needs_audio_in() -> None:
    async def listened(hub: Hub) -> tuple[int | None, str | None]:
        connection = await node(hub, capabilities={Capability.AUDIO_OUT})
        await connection.send(ListenEnd(turn=1).model_dump_json())
        return await closed(connection)

    assert run(listened) == (CloseCode.PROTOCOL_ERROR, "listen_end without audio_in")


def test_a_node_without_audio_out_gets_no_announcement() -> None:
    async def announce(hub: Hub) -> bool:
        async with await node(hub, "kitchen", capabilities=[Capability.AUDIO_IN]):
            return await hub.server.announce("kitchen", timer(), within=1)

    assert run(announce) is False


def test_a_lost_node_stops_its_turn() -> None:
    ears = Ears()
    ears.hangs = True

    async def leave(hub: Hub) -> None:
        async with await node(hub) as connection:
            await say(connection, 1, SECOND)
        await ears.stopped.wait()

    run(leave, ears)


@pytest.mark.parametrize(
    ("frames", "reason"),
    [
        (['{"type": "phrase_end", "turn": 1}'], "phrase_end 1 outside its phrase"),
        ([b"\x01\x00"], "audio outside a phrase"),
        (
            ['{"type": "phrase_start", "turn": 1}', '{"type": "phrase_start", "turn": 2}'],
            "phrase_start 2 before phrase_end",
        ),
        (['{"type": "hello", "node": "mac", "capabilities": []}'], "hello twice"),
        (['{"type": "speak", "turn": 1, "sample_rate": 24000}'], "unknown message type 'speak'"),
        (['{"type": "phrase_start", "turn": 0}'], "invalid message: turn: input should be"),
        (["ping"], "invalid message: invalid JSON"),
    ],
    ids=[
        "an end without a start",
        "stray audio",
        "two phrases",
        "two hellos",
        "a hub's",
        "turn 0",
        "not json",
    ],
)
def test_a_protocol_error_closes_the_connection_with_the_reason(
    capsys: pytest.CaptureFixture[str], frames: list[str | bytes], reason: str
) -> None:
    async def break_it(hub: Hub) -> tuple[int | None, str | None]:
        connection = await node(hub)
        for frame in frames:
            await connection.send(frame)
        return await closed(connection)

    code, got = run(break_it)
    assert code == CloseCode.PROTOCOL_ERROR
    assert got is not None
    assert got.startswith(reason)
    assert capsys.readouterr().err == f"mac: protocol error: {got}\n"


def test_a_phrase_needs_audio_in() -> None:
    async def break_it(hub: Hub) -> tuple[int | None, str | None]:
        connection = await node(hub, capabilities={Capability.AUDIO_OUT})
        await connection.send(PhraseStart(turn=1).model_dump_json())
        return await closed(connection)

    assert run(break_it) == (CloseCode.PROTOCOL_ERROR, "phrase_start without audio_in")


@pytest.mark.parametrize(
    ("first", "reason"),
    [
        ('{"type": "phrase_start", "turn": 1}', "phrase_start before hello"),
        (b"\x01\x00", "audio before hello"),
        (None, "no hello within 0.1 s"),
    ],
)
def test_a_connection_starts_with_hello(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    first: str | bytes | None,
    reason: str,
) -> None:
    monkeypatch.setattr(node_server, "HELLO_WITHIN", 0.1)

    async def skip_hello(hub: Hub) -> tuple[int | None, str | None]:
        connection = await knock(hub, hub.token)
        if first is not None:
            await connection.send(first)
        return await closed(connection)

    assert run(skip_hello) == (CloseCode.PROTOCOL_ERROR, reason)
    assert capsys.readouterr().err.endswith(f": protocol error: {reason}\n")


@pytest.mark.parametrize("subprotocols", [None, [Subprotocol("felix.v0")]])
def test_a_client_without_the_protocol_is_refused(subprotocols: list[Subprotocol] | None) -> None:
    async def offer(hub: Hub) -> int:
        with pytest.raises(InvalidStatus) as refused:
            await knock(hub, hub.token, subprotocols=subprotocols)
        return refused.value.response.status_code

    assert run(offer) == 400


def test_a_frame_over_the_largest_closes_the_connection() -> None:
    async def flood(hub: Hub) -> tuple[int | None, str | None]:
        connection = await node(hub)
        await connection.send(PhraseStart(turn=1).model_dump_json())
        await connection.send(bytes(LARGEST_FRAME + 2))
        return await closed(connection)

    code, _ = run(flood)
    assert code == CloseCode.MESSAGE_TOO_BIG


def test_a_node_connecting_again_replaces_its_old_connection(
    capsys: pytest.CaptureFixture[str],
) -> None:
    async def reconnect(hub: Hub) -> tuple[tuple[int | None, str | None], list[HubMessage | bytes]]:
        old = await node(hub)
        async with await node(hub) as new:
            replaced = await closed(old)
            await say(new, 1, SECOND)
            return replaced, await answer(new)

    replaced, got = run(reconnect)
    assert replaced == (
        CloseCode.POLICY_VIOLATION,
        "another node connected as mac; give one of them another name",
    )
    assert got[-1] == TurnEnd(turn=1)
    assert capsys.readouterr().out.count("mac disconnected") == 1


def test_the_hub_logs_each_nodes_round_trip_at_debug(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(node_server, "PING_EVERY", 0.05)
    caplog.set_level(logging.DEBUG, logger=node_server.__name__)

    async def idle(hub: Hub) -> None:
        async with await node(hub):
            await asyncio.sleep(0.2)

    run(idle)
    [first, *_] = [record for record in caplog.records if "round trip" in record.getMessage()]
    assert re.fullmatch(r"mac: round trip \d+ ms", first.getMessage())
    assert first.levelno == logging.DEBUG


def logged_turns(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [record.getMessage() for record in caplog.records if ": turn " in record.getMessage()]


def test_each_turn_logs_its_timings_from_the_end_of_the_phrase(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(node_server, "PING_EVERY", 0.05)
    caplog.set_level(logging.INFO, logger=node_server.__name__)

    async def after_a_ping(hub: Hub) -> None:
        async with await node(hub) as connection:
            await asyncio.sleep(0.2)
            await say(connection, 1, SECOND)
            await answer(connection)

    run(after_a_ping)
    [line] = logged_turns(caplog)
    assert re.fullmatch(
        r"mac: turn 1: text in 0\.\d\d s, first sentence in 0\.\d\d s,"
        r" first audio in 0\.\d\d s, round trip \d+ ms",
        line,
    )


def test_a_turn_without_audio_logs_only_when_the_text_came(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger=node_server.__name__)
    run(lambda hub: turn(hub, SECOND), Ears(Transcript("", None)))
    run(lambda hub: turn(hub, SECOND, capabilities=[Capability.AUDIO_IN]))
    lines = logged_turns(caplog)
    assert len(lines) == 2
    assert all(re.fullmatch(r"mac: turn 1: text in 0\.\d\d s", line) for line in lines)


def refusals(caplog: pytest.LogCaptureFixture) -> list[tuple[int, str]]:
    return [
        (record.levelno, record.getMessage())
        for record in caplog.records
        if record.name == node_server.__name__ and "refused" in record.getMessage()
    ]


async def refused(hub: Hub, token: str | None, **options: Any) -> tuple[int, bytes]:
    with pytest.raises(InvalidStatus) as error:
        await knock(hub, token, **options)
    return error.value.response.status_code, bytes(error.value.response.body)


@pytest.mark.parametrize(("token", "why"), [(None, "no token"), ("a guess", "unknown token")])
def test_a_node_without_its_token_is_refused_before_the_websocket_opens(
    caplog: pytest.LogCaptureFixture, token: str | None, why: str
) -> None:
    with caplog.at_level(logging.DEBUG):
        assert run(lambda hub: refused(hub, token)) == (401, f"{why}\n".encode())
    [(level, message)] = refusals(caplog)
    assert level == logging.INFO
    assert re.fullmatch(rf"felix: refused 127\.0\.0\.1:\d+: {why}", message)


def test_behind_a_proxy_a_refusal_names_the_address_it_forwards_for(
    caplog: pytest.LogCaptureFixture,
) -> None:
    forwarded = {"X-Forwarded-For": "198.51.100.1, 203.0.113.7"}
    with caplog.at_level(logging.INFO):
        run(lambda hub: refused(hub, "a guess", additional_headers=forwarded))
    assert refusals(caplog) == [(logging.INFO, "felix: refused 203.0.113.7: unknown token")]


def test_a_request_that_isnt_a_nodes_is_refused_with_only_a_debug_line(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.DEBUG):
        assert run(lambda hub: refused(hub, None, subprotocols=None)) == (401, b"no token\n")
    assert [level for level, _ in refusals(caplog)] == [logging.DEBUG]


async def hello(hub: Hub, token: str, name: str = "kitchen") -> ClientConnection:
    connection = await knock(hub, token)
    await connection.send(Hello(node=name, capabilities=frozenset(Capability)).model_dump_json())
    return connection


async def join(hub: Hub, code: str, name: str = "kitchen") -> str:
    """The token the hub gives for `code`."""
    async with await hello(hub, code, name) as connection:
        welcome = from_hub.validate_json(await connection.recv())
        assert isinstance(welcome, Welcome)
        assert await closed(connection) == (CloseCode.NORMAL_CLOSURE, "joined")
        return welcome.token


def test_a_node_joins_with_an_invite_then_connects_with_its_token(
    capsys: pytest.CaptureFixture[str],
) -> None:
    async def joining(hub: Hub) -> list[HubMessage | bytes]:
        token = await join(hub, hub.access.invite())
        async with await hello(hub, token) as connection:
            await say(connection, 1, SECOND)
            return await answer(connection)

    assert run(joining)[-1] == TurnEnd(turn=1)
    assert capsys.readouterr().out.splitlines()[:2] == ["kitchen joined", "kitchen connected"]


def test_an_invite_admits_once() -> None:
    async def twice(hub: Hub) -> tuple[int, bytes]:
        code = hub.access.invite()
        await join(hub, code)
        return await refused(hub, code)

    assert run(twice) == (401, b"unknown token\n")


def test_an_expired_invite_is_refused() -> None:
    async def late(hub: Hub) -> tuple[int, bytes]:
        then = datetime.now(UTC) - INVITE_FOR
        code = Access(StateFiles(directory()), now=lambda: then).invite()
        return await refused(hub, code)

    assert run(late) == (401, b"unknown token\n")


def test_an_invite_spent_after_the_handshake_is_refused(caplog: pytest.LogCaptureFixture) -> None:
    async def raced(hub: Hub) -> tuple[int | None, str | None]:
        code = hub.access.invite()
        slow = await knock(hub, code)
        await join(hub, code)
        await slow.send(Hello(node="hall", capabilities=frozenset(Capability)).model_dump_json())
        return await closed(slow)

    with caplog.at_level(logging.INFO):
        assert run(raced) == (CloseCode.POLICY_VIOLATION, "the invite was used or expired")
    [(_, message)] = refusals(caplog)
    assert message.endswith(": the invite was used or expired")


def test_a_joined_node_connects_only_under_its_name(caplog: pytest.LogCaptureFixture) -> None:
    async def renamed(hub: Hub) -> tuple[int | None, str | None]:
        token = await join(hub, hub.access.invite())
        return await closed(await hello(hub, token, "hall"))

    with caplog.at_level(logging.INFO):
        assert run(renamed) == (
            CloseCode.POLICY_VIOLATION,
            "this node joined as kitchen; to be hall, it joins again",
        )
    assert len(refusals(caplog)) == 1


def test_joining_again_under_a_name_revokes_its_old_token() -> None:
    async def rejoined(hub: Hub) -> tuple[int, bytes]:
        old = await join(hub, hub.access.invite())
        await join(hub, hub.access.invite())
        return await refused(hub, old)

    assert run(rejoined) == (401, b"unknown token\n")


@pytest.mark.parametrize("revoke", ["removed", "joined again"])
def test_a_node_whose_token_is_revoked_is_dropped(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], revoke: str
) -> None:
    monkeypatch.setattr(node_server, "RECHECK_EVERY", 0.05)

    async def revoked(hub: Hub) -> tuple[int | None, str | None]:
        token = await join(hub, hub.access.invite())
        connection = await hello(hub, token)
        local = await hello(hub, hub.token, "mac")
        if revoke == "removed":
            assert hub.access.remove("kitchen")
        else:
            await join(hub, hub.access.invite())
        dropped = await closed(connection)
        await say(local, 1, SECOND)
        assert (await answer(local))[-1] == TurnEnd(turn=1), "the local node stays"
        return dropped

    assert run(revoked) == (
        CloseCode.POLICY_VIOLATION,
        "the hub revoked this node's token; to join again, run felix invite",
    )
    out = capsys.readouterr().out
    assert "kitchen's token was revoked\nkitchen disconnected\n" in out


LAMP = Device(id="tuya:1", name="Люстра", room="Гостиная", kind=DeviceKind.LIGHT)
LIVING_ROOM = Hello(node="mac", capabilities=frozenset(Capability), room="Гостиная")


async def reaching(hub: Hub, *devices: Device, hello: Hello = LIVING_ROOM) -> ClientConnection:
    """A node that reaches `devices`, once the hub knows them."""
    connection = await knock(hub, hub.token)
    await connection.send(hello.model_dump_json())
    await connection.send(Devices(devices=devices).model_dump_json())
    await until(lambda: {d.id for d in devices} <= {d.id for d in hub.home.devices})
    return connection


async def until(done: Callable[[], bool]) -> None:
    while not done():  # noqa: ASYNC110 - the hub has no event for it
        await asyncio.sleep(0.01)


async def set_lamp(hub: Hub, on: bool = True) -> dict[str, DeviceFailure]:
    view = hub.home.of(Actor(node="mac"))
    return dict(await view.set([LAMP], DeviceState(on=on)))


def test_a_node_sets_the_devices_it_reported() -> None:
    async def lamp(hub: Hub) -> tuple[dict[str, DeviceFailure], HubMessage, str | None]:
        async with await reaching(hub, LAMP) as connection:
            setting = asyncio.create_task(set_lamp(hub))
            asked = from_hub.validate_json(await connection.recv())
            assert isinstance(asked, SetDevice)
            await connection.send(DeviceSet(request=asked.request).model_dump_json())
            room = [
                device.room
                for device in hub.home.of(Actor(node="mac")).find(Target(kind=DeviceKind.LIGHT))
            ]
            return await setting, asked, room[0] if room else None

    failed, asked, room = run(lamp)
    assert failed == {}
    assert asked == SetDevice(request=1, device="tuya:1", state=DeviceState(on=True))
    assert room == "Гостиная"


def test_a_device_the_node_cant_reach_is_unreachable() -> None:
    async def lamp(hub: Hub) -> dict[str, DeviceFailure]:
        async with await reaching(hub, LAMP) as connection:
            setting = asyncio.create_task(set_lamp(hub))
            asked = from_hub.validate_json(await connection.recv())
            assert isinstance(asked, SetDevice)
            answer = DeviceSet(request=asked.request, error="unreachable")
            await connection.send(answer.model_dump_json())
            return await setting

    assert run(lamp) == {"tuya:1": DeviceFailure.UNREACHABLE}


def test_a_node_that_leaves_mid_set_leaves_it_unreachable_then_offline() -> None:
    async def lamp(hub: Hub) -> tuple[dict[str, DeviceFailure], dict[str, DeviceFailure]]:
        connection = await reaching(hub, LAMP)
        setting = asyncio.create_task(set_lamp(hub))
        await connection.recv()
        await connection.close()
        during = await setting
        await until(lambda: "mac" not in hub.server.connected)
        return during, await set_lamp(hub)

    assert run(lamp) == ({"tuya:1": DeviceFailure.UNREACHABLE}, {"tuya:1": DeviceFailure.OFFLINE})


def test_a_late_answer_is_let_go_and_a_made_up_one_breaks_the_protocol() -> None:
    async def lamp(hub: Hub) -> tuple[int | None, str | None]:
        connection = await reaching(hub, LAMP)
        await connection.send(DeviceSet(request=7).model_dump_json())
        return await closed(connection)

    assert run(lamp) == (CloseCode.PROTOCOL_ERROR, "device_set 7 answers no set_device")


async def read_lamp(hub: Hub) -> DeviceState | DeviceFailure:
    view = hub.home.of(Actor(node="mac"))
    return (await view.states([LAMP]))[LAMP.id]


@pytest.mark.parametrize(
    ("answer", "read"),
    [
        (DeviceGot(request=1, state=DeviceState(on=True)), DeviceState(on=True)),
        (DeviceGot(request=1, error="unreachable"), DeviceFailure.UNREACHABLE),
    ],
)
def test_a_node_reads_the_devices_it_reported(
    answer: DeviceGot, read: DeviceState | DeviceFailure
) -> None:
    async def lamp(hub: Hub) -> tuple[DeviceState | DeviceFailure, HubMessage]:
        async with await reaching(hub, LAMP) as connection:
            reading = asyncio.create_task(read_lamp(hub))
            asked = from_hub.validate_json(await connection.recv())
            await connection.send(answer.model_dump_json())
            return await reading, asked

    assert run(lamp) == (read, GetDevice(request=1, device="tuya:1"))


def test_an_answer_to_another_request_breaks_the_protocol() -> None:
    async def lamp(hub: Hub) -> tuple[DeviceState | DeviceFailure, int | None, str | None]:
        connection = await reaching(hub, LAMP)
        reading = asyncio.create_task(read_lamp(hub))
        await connection.recv()
        await connection.send(DeviceSet(request=1).model_dump_json())
        return await reading, *await closed(connection)

    assert run(lamp) == (
        DeviceFailure.UNREACHABLE,
        CloseCode.PROTOCOL_ERROR,
        "device_set 1 answers no set_device",
    )


def test_devices_need_the_capability() -> None:
    async def lamp(hub: Hub) -> tuple[int | None, str | None]:
        hello = Hello(node="mac", capabilities=frozenset({Capability.AUDIO_IN}))
        connection = await knock(hub, hub.token)
        await connection.send(hello.model_dump_json())
        await connection.send(Devices(devices=(LAMP,)).model_dump_json())
        return await closed(connection)

    assert run(lamp) == (CloseCode.PROTOCOL_ERROR, "devices without the devices capability")


reports = TypeAdapter[AdminReport](AdminReport)
CODE = SetupField(name="code", label="User code")
MAC_TUYA = Setups(setups=(SetupInfo(plugin="tuya", status="9 devices"),))


async def admin(hub: Hub, token: str | None = None) -> ClientConnection:
    """An interface on the admin channel, with the local token unless given another."""
    headers = {"Authorization": f"Bearer {token or hub.token}"}
    subprotocols = [Subprotocol(ADMIN_SUBPROTOCOL)]
    return await connect(hub.url, additional_headers=headers, subprotocols=subprotocols)


async def report(connection: ClientConnection) -> Setups | SetupStep | SetupEnd:
    """The next report about setup flows: the rooms and browsers go by."""
    while True:
        match reports.validate_json(await connection.recv()):
            case Setups() | SetupStep() | SetupEnd() as found:
                return found
            case _:
                pass


async def next_of[T: AdminReport](connection: ClientConnection, kind: type[T]) -> T:
    """The next report of `kind`: others go by."""
    while not isinstance(found := reports.validate_json(await connection.recv()), kind):
        pass
    return found


async def setup_node(hub: Hub, listing: Setups = MAC_TUYA) -> ClientConnection:
    """A node that sets tuya up, once the hub knows it does."""
    connection = await node(hub)
    await connection.send(listing.model_dump_json())
    for _ in range(100):
        if hub.setup.listing().setups:
            break
        await asyncio.sleep(0.01)
    return connection


def test_an_admin_without_the_local_token_is_refused() -> None:
    async def knock_as_admin(hub: Hub) -> list[int]:
        token = hub.access.join(Invited(_invite(hub)), "kitchen")
        statuses = []
        for shown in ("nope", token):
            with pytest.raises(InvalidStatus) as refused:
                await admin(hub, shown)
            statuses.append(refused.value.response.status_code)
        return statuses

    assert run(knock_as_admin) == [401, 401]


def _invite(hub: Hub) -> str:
    """An invite's code, as `Invited` holds it."""
    code = hub.access.invite()
    admitted = hub.access.admit(code)
    assert isinstance(admitted, Invited)
    return admitted.code_sha256


def test_an_admin_hears_what_every_role_can_set_up() -> None:
    async def listed(hub: Hub) -> Setups | SetupStep | SetupEnd:
        async with await setup_node(hub), await admin(hub) as interface:
            return await report(interface)

    assert run(listed) == Setups(setups=(SetupInfo(plugin="tuya", node="mac", status="9 devices"),))


def test_a_nodes_flow_is_relayed_both_ways_under_the_admins_name() -> None:
    async def relayed(hub: Hub) -> list[object]:
        seen: list[object] = []
        async with await setup_node(hub) as mac, await admin(hub) as interface:
            await report(interface)
            start = SetupStart(flow="mine", plugin="tuya", node="mac")
            await interface.send(start.model_dump_json())
            started = from_hub.validate_json(await mac.recv())
            seen.append(started)
            assert isinstance(started, SetupStart)
            step = SetupStep(flow=started.flow, step=SetupForm(fields=(CODE,)))
            await mac.send(step.model_dump_json())
            seen.append(await report(interface))
            answered = SetupAnswer(flow="mine", values={"code": "ab12cd"})
            await interface.send(answered.model_dump_json())
            seen.append(from_hub.validate_json(await mac.recv()))
            end = SetupEnd(flow=started.flow, step=SetupDone(text="Linked"))
            await mac.send(end.model_dump_json())
            seen.append(await report(interface))
        return seen

    assert run(relayed) == [
        SetupStart(flow="1", plugin="tuya", node="mac"),
        SetupStep(flow="mine", step=SetupForm(fields=(CODE,))),
        SetupAnswer(flow="1", values={"code": "ab12cd"}),
        SetupEnd(flow="mine", step=SetupDone(text="Linked")),
    ]


def test_an_admin_that_leaves_cancels_its_flow_on_the_node() -> None:
    async def left(hub: Hub) -> HubMessage:
        async with await setup_node(hub) as mac:
            async with await admin(hub) as interface:
                await report(interface)
                start = SetupStart(flow="mine", plugin="tuya", node="mac")
                await interface.send(start.model_dump_json())
                await mac.recv()
            return from_hub.validate_json(await mac.recv())

    assert run(left) == SetupCancel(flow="1")


def test_a_node_that_leaves_fails_its_flow_and_lists_offline() -> None:
    async def gone(hub: Hub) -> tuple[object, object]:
        mac = await setup_node(hub)
        async with await admin(hub) as interface:
            await report(interface)
            start = SetupStart(flow="mine", plugin="tuya", node="mac")
            await interface.send(start.model_dump_json())
            await mac.recv()
            await mac.close()
            ended = await report(interface)
        async with await admin(hub) as again:
            return ended, await report(again)

    ended, listing = run(gone)
    assert ended == SetupEnd(flow="mine", step=SetupFailed(text="mac is offline"))
    assert listing == Setups(
        setups=(SetupInfo(plugin="tuya", node="mac", status="9 devices", online=False),)
    )


def test_a_flow_on_a_node_that_isnt_connected_fails_at_once() -> None:
    async def nowhere(hub: Hub) -> object:
        async with await admin(hub) as interface:
            await report(interface)
            start = SetupStart(flow="mine", plugin="tuya", node="kitchen")
            await interface.send(start.model_dump_json())
            return await report(interface)

    assert run(nowhere) == SetupEnd(flow="mine", step=SetupFailed(text="kitchen is offline"))


def test_setups_from_a_node_without_the_capability_break_the_protocol() -> None:
    async def undeclared(hub: Hub) -> tuple[int | None, str | None]:
        async with await node(hub, capabilities=[Capability.AUDIO_IN]) as connection:
            await connection.send(MAC_TUYA.model_dump_json())
            return await closed(connection)

    assert run(undeclared) == (
        CloseCode.PROTOCOL_ERROR,
        "setups without the setup capability",
    )


def spotify() -> Plugin:
    plugin = Plugin("spotify")

    @plugin.setup
    async def link(setup: Setup) -> SetupDone:
        answer = await setup.form(CODE)
        return SetupDone(text=f"Linked {answer['code']}")

    return plugin


def test_the_hubs_own_flow_runs_on_the_hub() -> None:
    class Tables(BaseModel):
        pass

    plugins = [spotify()]
    _, config = load(plugins, {}, {}, role="hub", tables=Tables)
    runner = SetupRunner(plugins, config)

    async def on_the_hub(hub: Hub) -> list[object]:
        async with await admin(hub) as interface:
            seen: list[object] = [await report(interface)]
            await interface.send(SetupStart(flow="mine", plugin="spotify").model_dump_json())
            seen.append(await report(interface))
            answered = SetupAnswer(flow="mine", values={"code": "ab12cd"})
            await interface.send(answered.model_dump_json())
            seen.append(await report(interface))
            return seen

    assert run(on_the_hub, setup=runner) == [
        Setups(setups=(SetupInfo(plugin="spotify"),)),
        SetupStep(flow="mine", step=SetupForm(fields=(CODE,))),
        SetupEnd(flow="mine", step=SetupDone(text="Linked ab12cd")),
    ]


async def fetch(
    hub: Hub, path: str, headers: Mapping[str, str] | None = None
) -> tuple[int, dict[str, str], str]:
    """A browser's GET on the hub's port: the status, headers and body."""
    url = urlsplit(hub.url)
    reader, writer = await asyncio.open_connection(url.hostname, url.port)
    fields = "".join(f"{k}: {v}\r\n" for k, v in {"Host": url.netloc, **(headers or {})}.items())
    writer.write(f"GET {path} HTTP/1.1\r\n{fields}\r\n".encode())
    head, _, body = (await reader.read()).partition(b"\r\n\r\n")
    writer.close()
    status, *got = head.decode().split("\r\n")
    return int(status.split()[1]), dict(field.split(": ", 1) for field in got), body.decode()


async def browse(hub: Hub, path: str) -> tuple[int, str]:
    """A browser's GET on the hub's port: the status and the body."""
    status, _, body = await fetch(hub, path)
    return status, body


LOGIN = SetupWait(text="Log in", link="https://accounts.example/authorize?state=s7ate", login=True)


def test_a_browser_back_from_a_nodes_login_answers_its_flow_once() -> None:
    async def back(hub: Hub) -> list[object]:
        async with await setup_node(hub) as mac, await admin(hub) as interface:
            await report(interface)
            start = SetupStart(flow="mine", plugin="tuya", node="mac")
            await interface.send(start.model_dump_json())
            started = from_hub.validate_json(await mac.recv())
            assert isinstance(started, SetupStart)
            await mac.send(SetupStep(flow=started.flow, step=LOGIN).model_dump_json())
            await report(interface)
            seen: list[object] = [await browse(hub, "/setup/callback?code=c0de&state=other")]
            seen.append(await browse(hub, "/setup/callback?code=c0de&state=s7ate"))
            seen.append(from_hub.validate_json(await mac.recv()))
            seen.append(await browse(hub, "/setup/callback?code=c0de&state=s7ate"))
            return seen

    assert run(back) == [
        (404, "No login waits for this.\n"),
        (200, "Done: back to Felix.\n"),
        SetupAnswer(flow="1", values={"code": "c0de", "state": "s7ate"}),
        (404, "No login waits for this.\n"),
    ]


def test_a_login_the_flow_moved_past_takes_no_browser() -> None:
    async def moved_on(hub: Hub) -> tuple[int, str]:
        async with await setup_node(hub) as mac, await admin(hub) as interface:
            await report(interface)
            start = SetupStart(flow="mine", plugin="tuya", node="mac")
            await interface.send(start.model_dump_json())
            await mac.recv()
            await mac.send(SetupStep(flow="1", step=LOGIN).model_dump_json())
            await report(interface)
            await mac.send(SetupStep(flow="1", step=SetupForm(fields=(CODE,))).model_dump_json())
            await report(interface)
            return await browse(hub, "/setup/callback?code=c0de&state=s7ate")

    assert run(moved_on) == (404, "No login waits for this.\n")


def test_a_browser_back_from_the_hubs_own_login_ends_its_flow() -> None:
    class Tables(BaseModel):
        pass

    plugin = Plugin("spotify")

    @plugin.setup
    async def link(setup: Setup) -> SetupDone:
        query = await setup.login(f"https://accounts.example/authorize?to={setup.redirect_uri}")
        return SetupDone(text=f"Linked {query['code']}")

    _, config = load([plugin], {}, {}, role="hub", tables=Tables)
    runner = SetupRunner([plugin], config, redirect_uri=lambda: "http://127.0.0.1:8765/back")

    async def on_the_hub(hub: Hub) -> tuple[object, ...]:
        async with await admin(hub) as interface:
            await report(interface)
            await interface.send(SetupStart(flow="mine", plugin="spotify").model_dump_json())
            shown = await report(interface)
            assert isinstance(shown, SetupStep)
            assert isinstance(shown.step, SetupWait)
            query = dict(parse_qsl(urlsplit(shown.step.link or "").query))
            browsed = await browse(hub, f"/setup/callback?code=c0de&state={query['state']}")
            return query["to"], browsed, await report(interface)

    assert run(on_the_hub, setup=runner) == (
        "http://127.0.0.1:8765/back",
        (200, "Done: back to Felix.\n"),
        SetupEnd(flow="mine", step=SetupDone(text="Linked c0de")),
    )


def test_an_admins_malformed_message_closes_its_channel() -> None:
    async def malformed(hub: Hub) -> tuple[int | None, str | None]:
        async with await admin(hub) as interface:
            await report(interface)
            await interface.send('{"type": "hello"}')
            return await closed(interface)

    code, _ = run(malformed)
    assert code == CloseCode.PROTOCOL_ERROR


def test_a_browser_gets_the_dashboards_page_where_nodes_connect(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<title>Felix</title>")

    async def browsing(hub: Hub) -> list[tuple[int, str]]:
        return [await browse(hub, "/"), await browse(hub, "/nope")]

    assert run(browsing, pages=DashboardFiles(tmp_path)) == [
        (200, "<title>Felix</title>"),
        (404, "Not found.\n"),
    ]


SAFARI = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Version/19.1 Safari/605.1.15"
PHONE = "Mozilla/5.0 (Linux; Android 16) Chrome/146.0.0.0 Mobile Safari/537.36"


async def pair(hub: Hub, code: str, agent: str = SAFARI) -> tuple[int, dict[str, str], str]:
    """The dashboard's page spending `code`."""
    return await fetch(hub, PAIR_PATH, {PAIR_HEADER: code, "User-Agent": agent})


async def paired(hub: Hub, agent: str = SAFARI) -> str:
    """The cookie a browser gets for a fresh code."""
    status, headers, _ = await pair(hub, hub.access.pairing_code(), agent)
    assert status == 204
    return headers["Set-Cookie"].split(";")[0]


async def page(hub: Hub, cookie: str, origin: str | None = "") -> ClientConnection:
    """The dashboard's page opening the admin channel; from the hub's own origin unless given."""
    shown = f"http://{urlsplit(hub.url).netloc}" if origin == "" else origin
    return await connect(
        hub.url,
        additional_headers={"Cookie": cookie},
        origin=Origin(shown) if shown else None,
        subprotocols=[Subprotocol(ADMIN_SUBPROTOCOL)],
    )


def test_a_browser_pairs_once_with_a_code_and_its_cookie_opens_the_admin_channel(
    capsys: pytest.CaptureFixture[str],
) -> None:
    async def pairing(hub: Hub) -> tuple[dict[str, str], tuple[int, dict[str, str], str], Browsers]:
        code = hub.access.pairing_code()
        status, headers, _ = await pair(hub, code)
        assert status == 204
        again = await pair(hub, code)
        async with await page(hub, headers["Set-Cookie"].split(";")[0]) as dashboard:
            return headers, again, await next_of(dashboard, Browsers)

    headers, (status, _, why), listed = run(pairing)
    cookie, cache = headers["Set-Cookie"], headers["Cache-Control"]
    assert re.fullmatch(r"felix=[\w-]+; Path=/; Max-Age=\d+; HttpOnly; SameSite=Strict", cookie)
    assert cache == "no-store"
    assert (status, why) == (
        401,
        "This pairing code was used or expired: run felix dashboard again\n",
    )
    [browser] = listed.browsers
    assert (browser.name, browser.you) == ("Safari on macOS", True)
    assert browser.seen is not None
    assert "Safari on macOS paired\n" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("cookie", "origin", "why"),
    [
        (None, "", "pair this browser first: run felix dashboard on the hub's machine"),
        ("felix=a-guess", "", "pair this browser first: run felix dashboard on the hub's machine"),
        ("ok", "https://evil.example", "another site's page may not manage Felix"),
        ("ok", None, "another site's page may not manage Felix"),
    ],
)
def test_only_a_paired_browser_on_the_hubs_own_page_opens_the_admin_channel(
    cookie: str | None, origin: str | None, why: str
) -> None:
    async def knocking(hub: Hub) -> tuple[int, bytes]:
        shown = await paired(hub) if cookie == "ok" else cookie or ""
        with pytest.raises(InvalidStatus) as refused:
            await page(hub, shown, origin)
        return refused.value.response.status_code, bytes(refused.value.response.body)

    assert run(knocking) == (401, f"{why}\n".encode())


def test_a_paired_browser_pairs_another_with_a_code_it_asks_for() -> None:
    async def phone(hub: Hub) -> tuple[Pairing, Browsers]:
        async with await page(hub, await paired(hub)) as dashboard:
            await next_of(dashboard, Browsers)
            await dashboard.send(PairStart().model_dump_json())
            pairing = await next_of(dashboard, Pairing)
            status, _, _ = await pair(hub, pairing.code, PHONE)
            assert status == 204
            return pairing, await next_of(dashboard, Browsers)

    pairing, listed = run(phone)
    assert pairing.within == PAIR_FOR.total_seconds()
    assert [(b.name, b.you) for b in listed.browsers] == [
        ("Safari on macOS", True),
        ("Chrome on Android", False),
    ]


def test_a_browser_removed_from_the_dashboard_is_dropped_and_refused() -> None:
    async def removed(hub: Hub) -> tuple[int | None, str | None]:
        mine, theirs = await paired(hub), await paired(hub, PHONE)
        async with await page(hub, mine) as dashboard, await page(hub, theirs) as other:
            await next_of(other, Browsers)
            [_, phone] = (await next_of(dashboard, Browsers)).browsers
            await dashboard.send(BrowserRemove(id=phone.id).model_dump_json())
            dropped = await closed(other)
            while len((await next_of(dashboard, Browsers)).browsers) > 1:
                pass
        with pytest.raises(InvalidStatus):
            await page(hub, theirs)
        return dropped

    assert run(removed) == (CloseCode.POLICY_VIOLATION, "this browser was removed: pair it again")


def test_a_browser_removed_on_the_hubs_machine_is_dropped(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(node_server, "RECHECK_EVERY", 0.05)

    async def removed(hub: Hub) -> tuple[int | None, str | None]:
        async with await page(hub, await paired(hub)) as dashboard:
            [browser] = (await next_of(dashboard, Browsers)).browsers
            assert hub.access.remove_browser(browser.id)
            return await closed(dashboard)

    assert run(removed) == (CloseCode.POLICY_VIOLATION, "this browser was removed: pair it again")


def test_the_admin_channel_hears_nodes_come_and_go() -> None:
    async def watched(hub: Hub) -> list[list[tuple[str, bool]]]:
        async with await admin(hub) as interface:
            seen = [await next_of(interface, Nodes)]
            mac = await node(hub)
            seen.append(await next_of(interface, Nodes))
            await mac.close()
            seen.append(await next_of(interface, Nodes))
        return [[(n.name, n.online) for n in nodes.nodes] for nodes in seen]

    assert run(watched) == [[], [("mac", True)], [("mac", False)]]
