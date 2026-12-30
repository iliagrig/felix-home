"""Wake word detection with livekit-wakeword's baked models. See docs/architecture/wakeword.md."""

from collections.abc import Callable
from pathlib import Path
from typing import Final

import numpy as np
from livekit.wakeword.model import FRAME_SAMPLES, WARMUP_FRAMES, session_options
from onnxruntime import InferenceSession, SessionOptions
from pydantic import BaseModel, Field

from felix_sdk import Plugin, WakeWord, WakeWordDetector, Woke

MODELS: Final = Path(__file__).parent / "models"
"""What this plugin ships: `<name>.onnx` and `<name>.json`, as `felix-wakeword` writes them."""
FORMAT: Final = "livekit-wakeword-v2"

type State = dict[str, np.ndarray]


class LiveKitConfig(BaseModel):
    model: str = Field(
        default="felix",
        description="A model this plugin ships, or the path to a .onnx felix-wakeword wrote",
    )
    threshold: float | None = Field(
        default=None, gt=0, lt=1, description="Score that wakes the node; default: the model's"
    )


class About(BaseModel):
    """A model's .json: what felix-wakeword measured as it baked or trained the model."""

    threshold: float = Field(gt=0, lt=1)
    sure: float | None
    pre_roll: float = Field(gt=0)
    spellings: tuple[str, ...] = Field(min_length=1)


plugin = Plugin("livekit", config=LiveKitConfig)


@plugin.provider
def wake_word_detector(config: LiveKitConfig) -> WakeWordDetector:
    return LiveKit(config)


class LiveKit:
    def __init__(self, config: LiveKitConfig) -> None:
        model = _model(config.model)
        about = _about(model)
        options = SessionOptions()
        # More threads would spin between chunks: most of a core, day and night, for no speed.
        options.intra_op_num_threads = 1
        self._session = InferenceSession(
            str(model),
            providers=["CPUExecutionProvider"],
            sess_options=session_options(options),
        )
        if self._session.get_modelmeta().custom_metadata_map.get("format") != FORMAT:
            raise ValueError(f"{model} isn't a {FORMAT} model")
        self._threshold = about.threshold if config.threshold is None else config.threshold
        self._sure = about.sure
        self.word = WakeWord(spellings=about.spellings, pre_roll=about.pre_roll)
        _, *outputs = self._session.get_outputs()
        self._states = [output.name.removesuffix("_out") for output in outputs]
        state = {
            put.name: np.zeros(put.shape, np.int64 if "int64" in put.type else np.float32)
            for put in self._session.get_inputs()
            if put.name != "chunk"
        }
        silence = np.zeros((1, FRAME_SAMPLES), np.float32)
        for _ in range(WARMUP_FRAMES):  # as in training: every stream starts from silence
            _, state = self._step(silence, state)
        self._warm = state

    def listen(self) -> Callable[[bytes], Woke | None]:
        # Each stream from the warm state: a step replaces its arrays, never changes them.
        state = self._warm
        pending = np.zeros(0, np.float32)
        rest = b""

        def heard(chunk: bytes) -> Woke | None:
            nonlocal state, pending, rest
            data = rest + chunk
            whole = len(data) - len(data) % 2
            rest = data[whole:]
            samples = np.frombuffer(data[:whole], np.int16).astype(np.float32) / 32768
            pending = np.concatenate([pending, samples])
            best = 0.0
            while len(pending) >= FRAME_SAMPLES:
                score, state = self._step(pending[None, :FRAME_SAMPLES], state)
                pending = pending[FRAME_SAMPLES:]
                best = max(best, score)
            if best < self._threshold:
                return None
            return Woke(best, sure=self._sure is not None and best >= self._sure)

        return heard

    def _step(self, frame: np.ndarray, state: State) -> tuple[float, State]:
        score, *after = self._session.run(None, {"chunk": frame, **state})
        return float(np.asarray(score).reshape(-1)[0]), dict(zip(self._states, after, strict=True))


def _model(name: str) -> Path:
    if name.endswith(".onnx") or "/" in name:
        path = Path(name).expanduser()
        if not path.is_file():
            raise FileNotFoundError(f"no model at {path}")
        return path
    if (path := MODELS / f"{name}.onnx").is_file():
        return path
    shipped = ", ".join(sorted(model.stem for model in MODELS.glob("*.onnx")))
    raise FileNotFoundError(
        f"no model {name!r}: this plugin ships {shipped}; or give the path to a .onnx"
        " felix-wakeword wrote"
    )


def _about(model: Path) -> About:
    description = model.with_suffix(".json")
    try:
        return About.model_validate_json(description.read_bytes())
    except FileNotFoundError:
        raise FileNotFoundError(
            f"no {description.name} beside {model.name}: felix-wakeword writes both"
        ) from None
