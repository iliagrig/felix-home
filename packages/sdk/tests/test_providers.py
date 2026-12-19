from collections.abc import AsyncIterable, AsyncIterator, Callable, Collection, Sequence

import pytest

from felix_sdk import (
    DeviceDriver,
    Embedder,
    LanguageDetector,
    Plugin,
    SpeechToText,
    TextToSpeech,
    Transcript,
    VoiceActivityDetector,
    WakeWord,
    WakeWordDetector,
    Woke,
)


class Letters:
    threshold = 0.8
    margin = 0.05

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        return [[float(len(text))] for text in texts]


def letters() -> Embedder:
    return Letters()


def test_provider_is_registered_for_its_return_annotation() -> None:
    plugin = Plugin("letters")
    created = []

    @plugin.provider
    def embedder() -> Embedder:
        created.append(True)
        return Letters()

    assert plugin.providers[Embedder].factory is embedder
    assert not created, "the hub creates a provider only if it picks it"
    assert isinstance(plugin.providers[Embedder].create(None), Letters)


class Scripts:
    async def detect(self, text: str, among: Collection[str]) -> str | None:
        language = "ru" if any("а" <= char <= "я" for char in text) else "en"  # noqa: RUF001 - Cyrillic
        return language if language in among else None


def test_a_plugin_provides_each_port_it_returns() -> None:
    plugin = Plugin("both")
    plugin.provider(letters)

    @plugin.provider
    def detector() -> LanguageDetector:
        return Scripts()

    assert plugin.providers.keys() == {Embedder, LanguageDetector}


class Echo:
    sample_rate = 24_000

    async def transcribe(self, audio: AsyncIterable[bytes], among: Collection[str]) -> Transcript:
        text = b"".join([chunk async for chunk in audio]).decode()
        return Transcript(text, next(iter(among), None))

    async def synthesize(self, text: str, language: str) -> AsyncIterator[bytes]:
        for word in f"{language}: {text}".split():
            yield word.encode()


class Loud:
    def listen(self) -> Callable[[bytes], bool]:
        return lambda chunk: bool(chunk.strip(b"\0"))


class Knock:
    """Wakes on any loud sample: sure when it's the loudest."""

    word = WakeWord(spellings=("knock",), pre_roll=0.5)

    def listen(self) -> Callable[[bytes], Woke | None]:
        def heard(chunk: bytes) -> Woke | None:
            loudest = max(chunk, default=0)
            return Woke(loudest / 255, sure=loudest == 255) if loudest >= 0x80 else None

        return heard


def test_the_hub_can_check_a_provider_against_its_port() -> None:
    assert isinstance(Letters(), Embedder)
    assert isinstance(Scripts(), LanguageDetector)
    assert not isinstance(Letters(), LanguageDetector)
    assert isinstance(Echo(), SpeechToText)
    assert isinstance(Echo(), TextToSpeech)
    assert not isinstance(Letters(), TextToSpeech)
    assert isinstance(Loud(), VoiceActivityDetector)
    assert not isinstance(Echo(), VoiceActivityDetector)
    assert isinstance(Knock(), WakeWordDetector)
    assert not isinstance(Loud(), WakeWordDetector)


def test_speech_ports_are_registered_like_any_port() -> None:
    plugin = Plugin("echo")

    @plugin.provider
    def hears() -> SpeechToText:
        return Echo()

    @plugin.provider
    def says() -> TextToSpeech:
        return Echo()

    @plugin.provider
    def listens() -> VoiceActivityDetector:
        return Loud()

    assert plugin.providers.keys() == {SpeechToText, TextToSpeech, VoiceActivityDetector}
    speech = plugin.providers[VoiceActivityDetector].create(None)
    assert isinstance(speech, VoiceActivityDetector)
    heard = speech.listen()
    assert (heard(bytes(4)), heard(b"\0\1")) == (False, True)


def test_a_wake_word_detector_is_registered_like_any_port() -> None:
    plugin = Plugin("knock")

    @plugin.provider
    def wakes() -> WakeWordDetector:
        return Knock()

    detector = plugin.providers[WakeWordDetector].create(None)
    assert isinstance(detector, WakeWordDetector)
    heard = detector.listen()
    assert [heard(b"\x01"), heard(b"\xff")] == [None, Woke(1.0, sure=True)]


def no_annotation():  # type: ignore[no-untyped-def]
    return Letters()


def not_a_port() -> Letters:
    return Letters()


def takes_args(model: str) -> Embedder:  # noqa: ARG001 - the point of the test
    return Letters()


@pytest.mark.parametrize("factory", [no_annotation, not_a_port, takes_args])
def test_bad_factories_fail_at_registration(factory: object) -> None:
    with pytest.raises(TypeError):
        Plugin("bad").provider(factory)  # type: ignore[type-var]


def test_a_plugin_provides_a_port_once() -> None:
    plugin = Plugin("letters")
    plugin.provider(letters)
    with pytest.raises(ValueError, match="already provides Embedder"):
        plugin.provider(letters)


def test_a_plugin_provides_a_device_driver() -> None:
    plugin = Plugin("tuya")

    @plugin.provider
    def driver() -> DeviceDriver:
        raise NotImplementedError

    assert DeviceDriver in plugin.providers
