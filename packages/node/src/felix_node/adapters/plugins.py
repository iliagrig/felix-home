"""The provider the node takes for each port it uses. See docs/adr/0008."""

from collections.abc import Sequence
from typing import Final

from felix_runtime.config import Config
from felix_runtime.plugins import StartupError, choose_provider, create, require_provider
from felix_sdk import DeviceDriver, Plugin, VoiceActivityDetector, WakeWordDetector

PORTS: Final = frozenset({DeviceDriver, VoiceActivityDetector, WakeWordDetector})
"""The node runs only plugins that provide one of these; the hub runs the rest. Drivers run on
either, where the config names them."""


def start_voice_activity_detector(
    plugins: Sequence[Plugin], config: Config
) -> VoiceActivityDetector:
    """The node runs without it, ending each phrase on Enter: the caller warns why."""
    chosen = require_provider(plugins, config, VoiceActivityDetector, "felix-vad-silero")
    if isinstance(vad := create(chosen, config), VoiceActivityDetector):
        return vad
    raise StartupError(
        f"voice activity detector {chosen[0]} doesn't implement VoiceActivityDetector"
    )


def start_wake_word_detector(plugins: Sequence[Plugin], config: Config) -> WakeWordDetector | None:
    """None if the user turned it off. Without one, Enter starts a phrase: the caller warns why."""
    if not any(WakeWordDetector in plugin.providers for plugin in plugins):
        raise StartupError("no wake word detector installed: install felix-wakeword-livekit")
    if (chosen := choose_provider(plugins, config, WakeWordDetector)) is None:
        return None
    if isinstance(detector := create(chosen, config), WakeWordDetector):
        return detector
    raise StartupError(f"wake word detector {chosen[0]} doesn't implement WakeWordDetector")
