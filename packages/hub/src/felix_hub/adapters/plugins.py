"""The provider the hub takes for each port it uses. See docs/adr/0008."""

from collections.abc import Sequence
from typing import Final

from felix_runtime.config import Config
from felix_runtime.plugins import (
    Chosen,
    StartupError,
    choose_provider,
    create,
    require_provider,
)
from felix_sdk import (
    DeviceDriver,
    Embedder,
    LanguageDetector,
    LanguageModel,
    MusicService,
    Plugin,
    SpeechToText,
    TextToSpeech,
)

PORTS: Final = frozenset(
    {
        DeviceDriver,
        Embedder,
        LanguageDetector,
        LanguageModel,
        MusicService,
        SpeechToText,
        TextToSpeech,
    }
)
"""The ports the hub uses: a plugin that provides only others runs on the node. Drivers run on
either, where the config names them."""


def choose_embedder(plugins: Sequence[Plugin], config: Config) -> Chosen:
    """Intents need an embedder: none is an error."""
    return require_provider(plugins, config, Embedder, "felix-embedding-fastembed")


def start_embedder(plugins: Sequence[Plugin], config: Config) -> Embedder:
    """The chosen embedder, created with its plugin's settings."""
    chosen = choose_embedder(plugins, config)
    if isinstance(embedder := create(chosen, config), Embedder):
        return embedder
    raise StartupError(f"embedder {chosen[0]} doesn't implement Embedder")


def start_language_detector(plugins: Sequence[Plugin], config: Config) -> LanguageDetector | None:
    """The chosen detector; without one, a turn is in the language STT heard, or `hub.language`."""
    if (chosen := choose_provider(plugins, config, LanguageDetector)) is None:
        return None
    if isinstance(detector := create(chosen, config), LanguageDetector):
        return detector
    raise StartupError(f"language detector {chosen[0]} doesn't implement LanguageDetector")


def start_language_model(plugins: Sequence[Plugin], config: Config) -> LanguageModel | None:
    """The chosen LLM; without one, a phrase the fast path misses isn't understood."""
    if (chosen := choose_provider(plugins, config, LanguageModel)) is None:
        return None
    if isinstance(model := create(chosen, config), LanguageModel):
        return model
    raise StartupError(f"language model {chosen[0]} doesn't implement LanguageModel")


def start_speech_to_text(plugins: Sequence[Plugin], config: Config) -> SpeechToText:
    """Voice can't run without it."""
    chosen = require_provider(plugins, config, SpeechToText, "felix-stt-gladia")
    if isinstance(stt := create(chosen, config), SpeechToText):
        return stt
    raise StartupError(f"speech to text {chosen[0]} doesn't implement SpeechToText")


def start_text_to_speech(plugins: Sequence[Plugin], config: Config) -> TextToSpeech:
    """Voice can't run without it."""
    chosen = require_provider(plugins, config, TextToSpeech, "felix-tts-elevenlabs")
    if isinstance(tts := create(chosen, config), TextToSpeech):
        return tts
    raise StartupError(f"text to speech {chosen[0]} doesn't implement TextToSpeech")
