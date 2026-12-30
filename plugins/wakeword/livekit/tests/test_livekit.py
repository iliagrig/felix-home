import json
import shutil
import wave
from functools import cache
from pathlib import Path

import pytest

from felix_sdk import SAMPLE_RATE, WakeWord, WakeWordDetector, Woke
from felix_wakeword_livekit import MODELS, LiveKit, LiveKitConfig, plugin

CLIPS = Path(__file__).parent / "clips"
"""Silero's ru_sibday saying «Феликс!» and «Феникс!»: the shipped model scores 0.80 and 0.001."""
CHUNK = SAMPLE_RATE // 10 * 2  # 0.1 s, as the mic sends it


@cache
def clip(name: str) -> bytes:
    with wave.open(str(CLIPS / f"{name}.wav")) as audio:
        frames: bytes = audio.readframes(audio.getnframes())
    return frames


@cache
def felix(threshold: float | None = None) -> LiveKit:
    return LiveKit(LiveKitConfig(threshold=threshold))


def woke(detector: LiveKit, audio: bytes, size: int = CHUNK) -> Woke | None:
    """The first wake in `audio` and the half second after it."""
    heard = detector.listen()
    audio += bytes(SAMPLE_RATE)
    return next(
        (woke for i in range(0, len(audio), size) if (woke := heard(audio[i : i + size]))), None
    )


def test_the_plugin_provides_a_wake_word_detector() -> None:
    detector = plugin.providers[WakeWordDetector].create(LiveKitConfig())
    assert isinstance(detector, WakeWordDetector)


def test_the_word_is_the_models() -> None:
    about = json.loads((MODELS / "felix.json").read_text())
    assert felix().word == WakeWord(tuple(about["spellings"]), about["pre_roll"])
    assert felix().word.spellings[0] == "феликс"


@pytest.mark.parametrize("size", [CHUNK, 100, 777, 2560, 5000])
def test_felix_wakes_it_and_fenix_doesnt(size: int) -> None:
    """A chunk can end mid-frame, even mid-sample: the rest waits for the next."""
    got = woke(felix(), clip("felix"), size)
    assert got is not None
    assert got.score >= 0.5
    assert woke(felix(), clip("fenix"), size) is None


def test_the_model_runs_on_one_thread() -> None:
    """The mic is always open: a pool of threads would spin between its chunks."""
    assert felix()._session.get_session_options().intra_op_num_threads == 1


def test_silence_doesnt() -> None:
    assert woke(felix(), bytes(SAMPLE_RATE * 3)) is None


def test_each_stream_starts_afresh() -> None:
    alone = woke(felix(), clip("felix"))
    other = felix().listen()
    other(clip("felix")[: len(clip("felix")) // 2])  # another stream, stopped mid-word
    assert woke(felix(), clip("felix")) == alone


def test_the_threshold_is_the_users() -> None:
    assert woke(felix(0.95), clip("felix")) is None
    lower = woke(felix(0.05), clip("felix"))
    assert lower is not None
    assert lower.score < 0.5, "a step the model's own threshold lets pass"


@pytest.mark.parametrize(("sure", "expected"), [(0.3, True), (0.99, False), (None, False)])
def test_a_wake_is_sure_at_the_models_sure_score(
    tmp_path: Path, sure: float | None, expected: bool
) -> None:
    model = baked(tmp_path, sure=sure)
    got = woke(LiveKit(LiveKitConfig(model=str(model))), clip("felix"))
    assert got is not None
    assert got.sure is expected


def baked(folder: Path, **about: object) -> Path:
    """A copy of the shipped model, as felix-wakeword bakes one, its .json changed by `about`."""
    model = folder / "mine.onnx"
    shutil.copy(MODELS / "felix.onnx", model)
    description = json.loads((MODELS / "felix.json").read_text()) | about
    model.with_suffix(".json").write_text(json.dumps(description))
    return model


def test_a_model_is_a_shipped_name_or_a_path(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="no model 'felx': this plugin ships felix;"):
        LiveKit(LiveKitConfig(model="felx"))
    with pytest.raises(FileNotFoundError, match="no model at"):
        LiveKit(LiveKitConfig(model=str(tmp_path / "gone.onnx")))
    model = baked(tmp_path)
    model.with_suffix(".json").unlink()
    with pytest.raises(FileNotFoundError, match=r"no mine\.json beside mine\.onnx"):
        LiveKit(LiveKitConfig(model=str(model)))
