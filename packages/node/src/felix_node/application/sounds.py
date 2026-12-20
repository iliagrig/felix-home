"""The node's sounds as Felix starts and stops listening: a cat perking up, a cat settling.

See docs/architecture/node.md#sounds.
"""

import math
import struct
from functools import cache
from typing import Final

RATE: Final = 24_000
LOUDNESS: Final = 0.4
"""The peak, of full scale: quieter than Felix's voice."""


@cache
def listening() -> bytes:
    """A glide up, rolled: «мрр↑»."""
    return _pcm(_chirp(420, 880, 0.28, roll=28))


@cache
def stopped() -> bytes:
    """A glide down, rolled slower over a low purr: «мрм↓»."""
    return _pcm(_chirp(620, 300, 0.42, roll=18, purr=0.15))


def _chirp(
    start: float, end: float, seconds: float, *, roll: float, purr: float = 0.0
) -> list[float]:
    """From `start` Hz to `end`, eased in and out. `roll` Hz wobble the loudness, as a cat's «рр»
    does, fading as the glide ends."""  # noqa: RUF002 - Russian
    samples, phase = [], 0.0
    for i in range(int(seconds * RATE)):
        t = i / RATE
        x = t / seconds
        phase += 2 * math.pi * (start + (end - start) * x * x * (3 - 2 * x)) / RATE
        rolled = 1 - 0.45 * (0.5 + 0.5 * math.sin(2 * math.pi * roll * t)) * (1 - x)
        voice = math.sin(phase) + 0.3 * math.sin(2 * phase) + 0.12 * math.sin(3 * phase)
        rumble = purr * math.sin(2 * math.pi * 90 * t)
        samples.append(_envelope(t, seconds) * rolled * (voice + rumble))
    return samples


def _envelope(t: float, seconds: float, attack: float = 0.015, decay: float = 2.5) -> float:
    if t < attack:
        return t / attack
    tail = min(1.0, (seconds - t) / 0.02)  # no click at the end
    return math.exp(-decay * (t - attack)) * max(tail, 0.0)


def _pcm(samples: list[float]) -> bytes:
    """16-bit mono, little-endian, as the speaker takes it."""
    scale = LOUDNESS * 32767 / max(map(abs, samples))
    return struct.pack(f"<{len(samples)}h", *(round(s * scale) for s in samples))
