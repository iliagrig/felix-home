"""Enter or the wake word starts a phrase, and so does speech right after an answer; a pause or
Enter ends it.

See docs/architecture/node.md#goal and docs/architecture/wakeword.md#goal.
"""

import asyncio
import sys
import threading
from collections.abc import AsyncIterable, AsyncIterator, Callable, Sequence
from dataclasses import replace
from typing import Any, Protocol

from felix_node.application import sounds
from felix_node.application.listening import DetectionError, Listener
from felix_node.application.talk import (
    Hub,
    HubUnreachableError,
    Outcome,
    Speaker,
    TurnError,
)
from felix_node.application.waking import WakeError, Waker, Woken

MIC_SETTINGS = "System Settings → Privacy & Security → Microphone"


class Recording(Protocol):
    def stop(self) -> None: ...

    def __aiter__(self) -> AsyncIterator[bytes]: ...


async def talk(  # noqa: PLR0913 - the node's parts, then its one setting
    hub: Hub,
    listener: Listener,
    speaker: Speaker,
    record: Callable[[], Recording],
    waker: Waker | None = None,
    *,
    sounds: bool = False,
) -> None:
    """Until Ctrl-D: each phrase goes to the hub, and its answer plays.

    With a `waker`, the mic stays open between turns: the word starts a phrase, as Enter does.
    With VAD, speech right after an answer starts one too, if the hub asks for it. With `sounds`,
    one plays as Felix starts listening, and one as it stops.
    """
    sounding = _Sounding(speaker, on=sounds)
    await _Console(hub, listener, sounding, record, waker).run()
    await sounding.done()


class _Sounding:
    """The speaker, with the node's sounds: a sound starts at once, and what plays next waits
    for it to end."""

    def __init__(self, speaker: Speaker, *, on: bool) -> None:
        self._speaker = speaker
        self._on = on
        self._sound: asyncio.Task[None] | None = None

    def sound(self, pcm: bytes) -> None:
        if self._on:
            self._sound = asyncio.create_task(self._after(self._sound, pcm))

    async def play(self, audio: AsyncIterable[bytes], sample_rate: int) -> None:
        await self.done()
        await self._speaker.play(audio, sample_rate)

    async def done(self) -> None:
        if self._sound:
            await asyncio.wait([self._sound])

    async def _after(self, before: asyncio.Task[None] | None, pcm: bytes) -> None:
        if before:
            await asyncio.wait([before])
        try:
            await self._speaker.play(_once(pcm), sounds.RATE)
        except Exception as error:
            _error(f"felix-node: the speaker failed: {error}")


async def _once(pcm: bytes) -> AsyncIterator[bytes]:
    yield pcm


class _Console:
    def __init__(
        self,
        hub: Hub,
        listener: Listener,
        speaker: _Sounding,
        record: Callable[[], Recording],
        waker: Waker | None,
    ) -> None:
        self._hub = hub
        self._listener = listener
        self._speaker = speaker
        self._record = record
        self._waker = waker
        self._keys = _lines()
        self._key = _next(self._keys)

    async def run(self) -> None:
        _say(_prompt(self._listener, self._waker))
        while True:
            recording = _opened(self._record) if self._waker else None
            try:
                woken = await self._woken(recording)
            except WakeError as error:
                if recording:
                    recording.stop()
                _error(f"felix-node: {error}; Enter starts a phrase")
                self._waker = None
                continue
            if self._key.done():
                if self._key.result() is None:
                    if recording:
                        recording.stop()
                    return
                self._key = _next(self._keys)
            if not self._hub.online:
                if recording:
                    recording.stop()
                _error("felix-node: hub unreachable")
                continue
            if await self._hub.quiet() and recording:
                recording.stop()  # it heard the announcement, and a phrase mustn't record one
                recording = None
                woken = replace(woken, before=()) if woken else None
            if recording is None and (recording := _opened(self._record)) is None:
                continue
            await self._converse(recording, woken)
            if self._quitting:
                return

    async def _converse(self, recording: Recording, woken: Woken | None) -> None:
        """A phrase and its follow-ups; then the sound of Felix no longer listening."""
        listen = await self._turn(recording, woken)
        while listen and not self._quitting:
            listen = await self._follow_up(listen)
        if not self._key.done():  # Ctrl-D quits, and Enter starts the next phrase at once
            self._speaker.sound(sounds.stopped())

    @property
    def _quitting(self) -> bool:
        return self._key.done() and self._key.result() is None

    async def _woken(self, recording: Recording | None) -> Woken | None:
        """What woke the node; None once a key is pressed."""
        if not (self._waker and recording):
            await asyncio.wait([self._key])
            return None
        waking = asyncio.create_task(self._waker.wait(recording))
        either: set[asyncio.Future[Any]] = {self._key, waking}
        await asyncio.wait(either, return_when=asyncio.FIRST_COMPLETED)
        if waking.done():
            return waking.result()
        waking.cancel()
        await asyncio.wait([waking])
        return None

    async def _follow_up(self, listen: float) -> float | None:
        """Hears the room `listen` seconds: speech that starts within them is a follow-up. Enter
        closes it, to start a phrase as ever. Returns the next window's seconds, if one opens."""
        if (recording := _opened(self._record)) is None:
            await self._hub.listened()
            return None
        _say("still listening…")
        hearing = asyncio.create_task(self._listener.speech(recording, within=listen))
        either: set[asyncio.Future[Any]] = {self._key, hearing}
        await asyncio.wait(either, return_when=asyncio.FIRST_COMPLETED)
        if not hearing.done():  # a key: the main loop takes it
            hearing.cancel()
            await asyncio.wait([hearing])
            recording.stop()
            return None
        try:
            before = hearing.result()
        except DetectionError as error:
            before = None
            _error(f"felix-node: {error}")
        if before is None or await self._hub.quiet():  # silence, or it heard an announcement
            recording.stop()
            await self._hub.listened()
            return None
        if not self._hub.online:
            recording.stop()
            _error("felix-node: hub unreachable")
            return None
        return await self._turn(recording, follow_up=before)

    async def _turn(
        self,
        recording: Recording,
        woken: Woken | None = None,
        *,
        follow_up: Sequence[bytes] | None = None,
    ) -> float | None:
        """Seconds to hear the room for a follow-up once it's over, if the hub asks for it.

        `follow_up`: the audio from just before the speech that started one.
        """
        if follow_up is None:
            _say(f"woke: {woken.wake.score:.2f}" if woken else "listening…")
            self._speaker.sound(sounds.listening())
        before = follow_up if follow_up is not None else woken.before if woken else ()
        phrase = self._listener.phrase(recording, before=before, speaking=follow_up is not None)
        asking = asyncio.create_task(
            self._hub.turn(
                phrase,
                self._speaker,
                wake=woken.wake if woken else None,
                follow_up=follow_up is not None,
            )
        )
        ended = asyncio.create_task(phrase.ended.wait())
        either: set[asyncio.Future[Any]] = {self._key, ended, asking}
        await asyncio.wait(either, return_when=asyncio.FIRST_COMPLETED)
        recording.stop()
        ended.cancel()
        if self._key.done() and not self._quitting:
            self._key = _next(self._keys)  # that Enter ended the phrase; the next starts another
        try:
            turn = await asking
        except HubUnreachableError as error:
            _error(f"felix-node: hub unreachable: {error}")
        except (TurnError, DetectionError) as error:
            _error(f"felix-node: {error}")
        else:
            _report(turn.outcome, silent=phrase.silent, follow_up=follow_up is not None)
            return turn.listen if self._listener.ends_on_pause else None
        return None


def _prompt(listener: Listener, waker: Waker | None) -> str:
    start = f'Say "{waker.word}" or press Enter' if waker else "Enter"
    done = "a pause" if listener.ends_on_pause else "Enter again"
    return f"{start}: talk, {done}: done, Ctrl-D: quit"


def _opened(record: Callable[[], Recording]) -> Recording | None:
    try:
        return record()
    except Exception as error:
        _error(f"felix-node: the microphone failed: {error}")
        return None


def _report(outcome: Outcome, *, silent: bool, follow_up: bool) -> None:
    """A follow-up that got no answer was for someone else, as likely as not: nothing to say."""
    if silent:
        hint = f": allow it in {MIC_SETTINGS}" if sys.platform == "darwin" else ""
        _error(f"felix-node: the microphone sent only silence{hint}")
    elif outcome is Outcome.NOTHING_HEARD and not follow_up:
        _say("(nothing heard)")
    elif outcome is Outcome.FAILED:
        _error("felix-node: the hub couldn't answer; its console says why")


def _next(keys: AsyncIterator[str]) -> asyncio.Future[str | None]:
    """The next line, or None at EOF; pending until the user types it."""
    return asyncio.ensure_future(anext(keys, None))


async def _lines() -> AsyncIterator[str]:
    # A daemon thread, not asyncio.to_thread: Ctrl-C mustn't wait for a blocked read.
    loop = asyncio.get_running_loop()
    queue = asyncio.Queue[str | None]()

    def read() -> None:
        for line in sys.stdin:
            loop.call_soon_threadsafe(queue.put_nowait, line)
        loop.call_soon_threadsafe(queue.put_nowait, None)

    threading.Thread(target=read, daemon=True).start()
    while (line := await queue.get()) is not None:
        yield line


def _say(line: str) -> None:
    sys.stdout.write(line + "\n")
    sys.stdout.flush()


def _error(line: str) -> None:
    sys.stderr.write(line + "\n")
