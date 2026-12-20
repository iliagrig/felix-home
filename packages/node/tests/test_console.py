import asyncio
import io
import queue
import sys
import threading
from collections.abc import AsyncIterable, AsyncIterator, Callable, Iterable, Iterator
from functools import partial

import pytest

from felix_node.adapters import console
from felix_node.application import sounds
from felix_node.application.listening import Listener
from felix_node.application.talk import Ended, HubUnreachableError, Outcome, Speaker
from felix_node.application.waking import Waker
from felix_protocol import SAMPLE_RATE, Wake
from felix_sdk import WakeWord, Woke

SPEECH = b"\x7f\x00" * (SAMPLE_RATE // 10)
HUSH = b"\x01\x00" * (SAMPLE_RATE // 10)


class Loudness:
    def __init__(self, fails: Exception | None = None) -> None:
        self.fails = fails

    def listen(self) -> Callable[[bytes], bool]:
        def speech(chunk: bytes) -> bool:
            if self.fails:
                raise self.fails
            return max(chunk, default=0) >= 0x40

        return speech


class Hub:
    """Hears each phrase whole, then ends the turn with `outcome`."""

    def __init__(
        self,
        outcome: Outcome | Exception = Outcome.ANSWERED,
        *,
        online: bool = True,
        first: Callable[[], object] = list,
        then: Callable[[], object] = list,
        listens: Iterable[float] = (),
    ) -> None:
        """`first` runs as a turn starts, `then` once it's over. The first turns ask the node to
        hear the room for `listens` seconds each."""
        self.outcome = outcome
        self.online = online
        self.first = first
        self.then = then
        self.listens = list(listens)
        self.heard: list[bytes] = []
        self.follow_ups: list[bool] = []
        self.announcing = False
        """An announcement plays until the first phrase would record it."""
        self.events: list[str] = []
        self.wakes: list[Wake | None] = []

    async def listened(self) -> None:
        self.events.append("listened")

    async def quiet(self) -> bool:
        if not self.announcing:
            return False
        await asyncio.sleep(0.05)
        self.events.append("announcement heard")
        self.announcing = False
        return True

    async def turn(
        self,
        phrase: AsyncIterable[bytes],
        speaker: Speaker,
        *,
        wake: Wake | None = None,
        follow_up: bool = False,
    ) -> Ended:
        self.wakes.append(wake)
        self.follow_ups.append(follow_up)
        self.first()
        if self.outcome is Outcome.FAILED:
            return Ended(Outcome.FAILED)  # as the hub does when speech to text fails mid-phrase
        self.heard.append(b"".join([chunk async for chunk in phrase]))
        if isinstance(self.outcome, Exception):
            raise self.outcome
        if self.outcome is Outcome.ANSWERED:
            await speaker.play(chunks(b"answer"), 24_000)
        self.then()
        return Ended(self.outcome, self.listens.pop(0) if self.listens else None)


class Speakers:
    def __init__(self, then: Callable[[bytes], object] = lambda _: None) -> None:
        """`then` hears each sound once it's played."""
        self.played: list[bytes] = []
        self.then = then

    async def play(self, audio: AsyncIterable[bytes], sample_rate: int) -> None:  # noqa: ARG002 - the port's signature
        self.played.append(b"".join([chunk async for chunk in audio]))
        self.then(self.played[-1])


class Recording:
    """What the mic records before `stop`."""

    def __init__(self, recorded: Iterable[bytes], on_stop: Callable[[], object] = list) -> None:
        self.recorded = list(recorded)
        self.stopped = asyncio.Event()
        self.on_stop = on_stop

    def stop(self) -> None:
        self.stopped.set()
        self.on_stop()

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for chunk in self.recorded:
            yield chunk
        await self.stopped.wait()


async def chunks(*recorded: bytes) -> AsyncIterator[bytes]:
    for chunk in recorded:
        yield chunk


def talk(  # noqa: PLR0913 - what each test varies
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    hub: Hub,
    keys: str,
    recorded: Iterable[bytes] = (b"\x01\x00",),
    *,
    speaker: Speakers | None = None,
    vad: Loudness | None = None,
) -> tuple[str, str]:
    monkeypatch.setattr(sys, "stdin", io.StringIO(keys))
    listener = Listener(vad, pause=0.5)
    record = partial(Recording, recorded)
    asyncio.run(console.talk(hub, listener, speaker or Speakers(), record))
    return capsys.readouterr()


def test_enter_starts_and_ends_a_phrase_and_the_answer_plays(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    hub, speaker = Hub(), Speakers()
    out, err = talk(monkeypatch, capsys, hub, "\n\n", speaker=speaker)
    assert out == "Enter: talk, Enter again: done, Ctrl-D: quit\nlistening…\n"
    assert err == ""
    assert hub.heard == [b"\x01\x00"]
    assert speaker.played == [b"answer"]


@pytest.mark.parametrize(
    ("hub", "keys", "said"),
    [
        (Hub(Outcome.NOTHING_HEARD), "\n\n", ("(nothing heard)\n", "")),
        # One Enter: the hub ends a failed turn itself, and a second Enter would start another.
        (
            Hub(Outcome.FAILED),
            "\n",
            ("", "felix-node: the hub couldn't answer; its console says why\n"),
        ),
        (
            Hub(HubUnreachableError("no pong within 3 s")),
            "\n\n",
            ("", "felix-node: hub unreachable: no pong within 3 s\n"),
        ),
    ],
    ids=["nothing heard", "the hub failed", "the link was lost"],
)
def test_a_turn_without_an_answer_says_why(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    hub: Hub,
    keys: str,
    said: tuple[str, str],
) -> None:
    out, err = talk(monkeypatch, capsys, hub, keys)
    assert out.removeprefix("Enter: talk, Enter again: done, Ctrl-D: quit\nlistening…\n") == said[0]
    assert err == said[1]


def test_offline_enter_says_the_hub_is_unreachable_without_recording(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def no_mic() -> Recording:
        raise AssertionError("recorded")

    monkeypatch.setattr(sys, "stdin", io.StringIO("\n"))
    asyncio.run(console.talk(Hub(online=False), Listener(None, pause=0.5), Speakers(), no_mic))
    assert capsys.readouterr().err == "felix-node: hub unreachable\n"


def test_a_blocked_microphone_on_a_mac_says_where_to_allow_it(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "platform", "darwin")
    _, err = talk(monkeypatch, capsys, Hub(Outcome.NOTHING_HEARD), "\n\n", [bytes(3200)])
    assert err == (
        "felix-node: the microphone sent only silence: "
        "allow it in System Settings → Privacy & Security → Microphone\n"
    )


def test_a_microphone_that_cant_open_is_reported(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def no_mic() -> Recording:
        raise OSError("no input device")

    monkeypatch.setattr(sys, "stdin", io.StringIO("\n"))
    asyncio.run(console.talk(Hub(), Listener(None, pause=0.5), Speakers(), no_mic))
    assert capsys.readouterr().err == "felix-node: the microphone failed: no input device\n"


def test_a_failing_voice_activity_detector_is_reported(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    vad = Loudness(fails=RuntimeError("no model"))
    # One Enter: the failure ends the turn, and a second Enter would start another.
    _, err = talk(monkeypatch, capsys, Hub(), "\n", [SPEECH], vad=vad)
    assert err == "felix-node: voice activity detection failed: no model\n"


def test_ctrl_d_while_listening_ends_after_the_turn(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    speaker = Speakers()
    out, _ = talk(monkeypatch, capsys, Hub(), "\n", speaker=speaker)
    assert out.endswith("listening…\n")
    assert speaker.played == [b"answer"]


def test_a_turn_the_hub_ends_early_stops_the_recording(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _, err = talk(monkeypatch, capsys, Hub(Outcome.FAILED), "\n", [SPEECH])
    assert err == "felix-node: the hub couldn't answer; its console says why\n"


class Keyboard:
    """Presses Enter `times`, each after the mic stopped: a pause, not a key, ends each phrase."""

    def __init__(self, times: int) -> None:
        self.times = times
        self.stopped = threading.Semaphore(0)

    def __iter__(self) -> Iterator[str]:
        for _ in range(self.times):
            yield "\n"
            self.stopped.acquire(timeout=5)


def test_a_pause_ends_the_phrase_and_the_next_enter_starts_another(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    keyboard = Keyboard(times=2)
    monkeypatch.setattr(sys, "stdin", keyboard)
    hub = Hub()
    recorded = [SPEECH, *[HUSH] * 5]

    def record() -> Recording:
        return Recording(recorded, on_stop=keyboard.stopped.release)

    asyncio.run(console.talk(hub, Listener(Loudness(), pause=0.5), Speakers(), record))
    out, err = capsys.readouterr()
    assert out == "Enter: talk, a pause: done, Ctrl-D: quit\n" + "listening…\n" * 2
    assert err == ""
    assert hub.heard == [b"".join(recorded)] * 2


def test_enter_during_an_announcement_records_once_its_heard(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    hub = Hub()
    hub.announcing = True

    def record() -> Recording:
        hub.events.append("recording")
        return Recording([b"\x01\x00"])

    monkeypatch.setattr(sys, "stdin", io.StringIO("\n\n"))
    asyncio.run(console.talk(hub, Listener(None, pause=0.5), Speakers(), record))
    capsys.readouterr()
    assert hub.events == ["announcement heard", "recording"]


def test_enter_ends_a_phrase_before_the_pause(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    hub = Hub()
    talk(monkeypatch, capsys, hub, "\n\n", [SPEECH], vad=Loudness())
    assert hub.heard == [SPEECH]


KNOCK = b"\x55\x00" * (SAMPLE_RATE // 10)
"""0.1 s that completes the word."""


class Knocks:
    """Wakes on a knock, unsure."""

    word = WakeWord(spellings=("knock",), pre_roll=0.15)

    def __init__(self, fails: Exception | None = None) -> None:
        self.fails = fails

    def listen(self) -> Callable[[bytes], Woke | None]:
        if self.fails:
            raise self.fails
        return lambda chunk: Woke(0.6, sure=False) if 0x55 in chunk else None


class Mic:
    """An open mic: what the test puts in comes out, until `stop`."""

    def __init__(self, *recorded: bytes, on_stop: Callable[[], object] = list) -> None:
        self.chunks = asyncio.Queue[bytes | None]()
        self.put(*recorded)
        self.on_stop = on_stop
        self.stopped = False

    def put(self, *recorded: bytes) -> None:
        for chunk in recorded:
            self.chunks.put_nowait(chunk)

    def stop(self) -> None:
        self.stopped = True
        self.chunks.put_nowait(None)
        self.on_stop()

    async def __aiter__(self) -> AsyncIterator[bytes]:
        while (chunk := await self.chunks.get()) is not None:
            yield chunk


class Typing:
    """A keyboard the test types on: `quit` is Ctrl-D."""

    def __init__(self) -> None:
        self.lines = queue.Queue[str | None]()

    def __iter__(self) -> Iterator[str]:
        while (line := self.lines.get(timeout=5)) is not None:
            yield line

    def enter(self) -> None:
        self.lines.put("\n")

    def quit(self) -> None:
        self.lines.put(None)


def awake(  # noqa: PLR0913 - what each test varies
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    hub: Hub,
    typing: Typing,
    *,
    mics: list[Mic],
    detector: Knocks | None = None,
    speaker: Speakers | None = None,
    sounds: bool = False,
) -> tuple[str, str]:
    """Talks with the wake word on; each phrase opens the next of `mics`, then empty ones."""
    monkeypatch.setattr(sys, "stdin", typing)
    opened = iter(mics)

    async def main() -> None:
        listener, waker = Listener(Loudness(), pause=0.5), Waker(detector or Knocks())
        record = lambda: next(opened, None) or Mic()  # noqa: E731 - a factory in one line
        speaking = speaker or Speakers()
        await asyncio.wait_for(
            console.talk(hub, listener, speaking, record, waker, sounds=sounds), 5
        )

    asyncio.run(main())
    return capsys.readouterr()


PROMPT = 'Say "Knock" or press Enter: talk, a pause: done, Ctrl-D: quit\n'


def test_the_word_starts_a_phrase_from_just_before_it(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    typing = Typing()
    hub = Hub(then=typing.quit)
    mic = Mic(HUSH, KNOCK, SPEECH, *[HUSH] * 8)
    out, err = awake(monkeypatch, capsys, hub, typing, mics=[mic])
    assert out == PROMPT + "woke: 0.60\n"
    assert err == ""
    assert hub.wakes == [Wake(score=0.6, sure=False, spellings=("knock",))]
    assert hub.heard == [HUSH[len(HUSH) // 2 :] + KNOCK + SPEECH + HUSH * 5]
    assert mic.stopped, "Felix doesn't hear itself"


def test_the_word_during_an_announcement_records_once_its_heard(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    typing = Typing()
    hub = Hub(then=typing.quit)
    hub.announcing = True
    heard, after = Mic(HUSH, KNOCK), Mic(SPEECH, *[HUSH] * 8)
    awake(monkeypatch, capsys, hub, typing, mics=[heard, after])
    assert heard.stopped
    assert hub.wakes == [Wake(score=0.6, sure=False, spellings=("knock",))]
    assert hub.heard == [SPEECH + HUSH * 5]


def test_enter_still_starts_a_phrase(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    typing, mic = Typing(), Mic()
    # The user speaks once Enter has started the phrase.
    hub = Hub(first=lambda: mic.put(SPEECH, *[HUSH] * 5), then=typing.quit)
    typing.enter()
    out, _ = awake(monkeypatch, capsys, hub, typing, mics=[mic])
    assert out == PROMPT + "listening…\n"
    assert hub.wakes == [None]
    assert hub.heard == [SPEECH + HUSH * 5]


def test_ctrl_d_while_waiting_for_the_word_closes_the_mic(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    typing, mic = Typing(), Mic(HUSH)
    typing.quit()
    out, _ = awake(monkeypatch, capsys, Hub(), typing, mics=[mic])
    assert out == PROMPT
    assert mic.stopped


def test_the_word_with_the_hub_offline_says_so_and_listens_on(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    typing = Typing()
    hub = Hub(online=False)
    _, err = awake(monkeypatch, capsys, hub, typing, mics=[Mic(KNOCK, on_stop=typing.quit)])
    assert err == "felix-node: hub unreachable\n"
    assert hub.heard == []


def test_a_failing_detector_leaves_enter(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    typing = Typing()
    detector = Knocks(fails=RuntimeError("bad model"))
    mics = [Mic(on_stop=typing.quit)]
    _, err = awake(monkeypatch, capsys, Hub(), typing, mics=mics, detector=detector)
    assert err == "felix-node: wake word detection failed: bad model; Enter starts a phrase\n"


def test_speech_right_after_an_answer_follows_up_from_just_before_it(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    typing = Typing()

    def after_the_follow_up() -> None:
        if len(hub.heard) == 2:
            typing.quit()

    hub = Hub(listens=[0.5], then=after_the_follow_up)
    woke, room = Mic(KNOCK, SPEECH, *[HUSH] * 5), Mic(*[HUSH] * 4, SPEECH, *[HUSH] * 8)
    out, err = awake(monkeypatch, capsys, hub, typing, mics=[woke, room])
    assert out == PROMPT + "woke: 0.60\nstill listening…\n"
    assert err == ""
    assert (hub.wakes[1], hub.follow_ups) == (None, [False, True])
    assert hub.heard[1] == HUSH * 3 + SPEECH + HUSH * 5
    assert room.stopped, "Felix doesn't hear itself"


def test_silence_after_an_answer_brings_back_the_word(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    typing = Typing()
    hub = Hub(listens=[0.3])
    woke, room = Mic(KNOCK, SPEECH, *[HUSH] * 5), Mic(*[HUSH] * 5, SPEECH, on_stop=typing.quit)
    out, _ = awake(monkeypatch, capsys, hub, typing, mics=[woke, room])
    assert out == PROMPT + "woke: 0.60\nstill listening…\n"
    assert hub.follow_ups == [False]
    assert hub.events == ["listened"]


def test_an_announcement_closes_the_window(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    typing = Typing()
    hub = Hub(listens=[0.5])
    hub.then = lambda: setattr(hub, "announcing", True)
    woke, room = Mic(KNOCK, SPEECH, *[HUSH] * 5), Mic(SPEECH, on_stop=typing.quit)
    awake(monkeypatch, capsys, hub, typing, mics=[woke, room])
    assert hub.events == ["announcement heard", "listened"]
    assert hub.follow_ups == [False]


def test_enter_during_the_window_starts_a_phrase_as_ever(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    typing = Typing()
    woke, room, phrase = Mic(KNOCK, SPEECH, *[HUSH] * 5), Mic(), Mic()

    def speak_once_enter_started_it() -> None:
        if len(hub.wakes) == 2:
            phrase.put(SPEECH, *[HUSH] * 5)

    def enter_then_quit() -> None:
        typing.quit() if len(hub.heard) == 2 else typing.enter()

    hub = Hub(listens=[5], first=speak_once_enter_started_it, then=enter_then_quit)
    out, _ = awake(monkeypatch, capsys, hub, typing, mics=[woke, room, phrase])
    assert out == PROMPT + "woke: 0.60\nstill listening…\nlistening…\n"
    assert hub.follow_ups == [False, False]
    assert room.stopped
    assert hub.events == [], "the phrase Enter started closes the window"


def test_a_sound_marks_where_felix_starts_listening_and_one_where_it_stops(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    typing = Typing()

    def quit_once_it_stops(played: bytes) -> None:
        if played == sounds.stopped():
            typing.quit()

    speaker = Speakers(then=quit_once_it_stops)
    hub = Hub(listens=[0.3])
    woke, room = Mic(KNOCK, SPEECH, *[HUSH] * 5), Mic(*[HUSH] * 5)
    awake(monkeypatch, capsys, hub, typing, mics=[woke, room], speaker=speaker, sounds=True)
    assert speaker.played == [sounds.listening(), b"answer", sounds.stopped()]
    assert hub.events == ["listened"]


def test_no_sound_as_a_follow_up_starts(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    typing = Typing()
    speaker = Speakers()

    def after_the_follow_up() -> None:
        if len(hub.heard) == 2:
            typing.quit()

    hub = Hub(listens=[0.5], then=after_the_follow_up)
    woke, room = Mic(KNOCK, SPEECH, *[HUSH] * 5), Mic(*[HUSH] * 4, SPEECH, *[HUSH] * 8)
    awake(monkeypatch, capsys, hub, typing, mics=[woke, room], speaker=speaker, sounds=True)
    assert speaker.played[:3] == [sounds.listening(), b"answer", b"answer"]


def test_enter_in_the_window_sounds_as_felix_starts_listening_again(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    typing = Typing()
    speaker = Speakers()
    woke, room, phrase = Mic(KNOCK, SPEECH, *[HUSH] * 5), Mic(), Mic()

    def speak_once_enter_started_it() -> None:
        if len(hub.wakes) == 2:
            phrase.put(SPEECH, *[HUSH] * 5)

    def enter_then_quit() -> None:
        typing.quit() if len(hub.heard) == 2 else typing.enter()

    hub = Hub(listens=[5], first=speak_once_enter_started_it, then=enter_then_quit)
    mics = [woke, room, phrase]
    awake(monkeypatch, capsys, hub, typing, mics=mics, speaker=speaker, sounds=True)
    listening = sounds.listening()
    assert speaker.played[:4] == [listening, b"answer", listening, b"answer"]


def test_sounds_off_play_only_answers(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    typing = Typing()
    speaker = Speakers()
    woke, room = Mic(KNOCK, SPEECH, *[HUSH] * 5), Mic(*[HUSH] * 5, on_stop=typing.quit)
    awake(monkeypatch, capsys, Hub(listens=[0.3]), typing, mics=[woke, room], speaker=speaker)
    assert speaker.played == [b"answer"]


def test_without_voice_activity_detection_no_window_opens(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    out, _ = talk(monkeypatch, capsys, Hub(listens=[8]), "\n\n")
    assert out == "Enter: talk, Enter again: done, Ctrl-D: quit\nlistening…\n"
