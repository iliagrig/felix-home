import struct
from collections.abc import Callable
from itertools import pairwise

import pytest

from felix_node.application import sounds


def samples(pcm: bytes) -> tuple[int, ...]:
    return struct.unpack(f"<{len(pcm) // 2}h", pcm)


def crossings(part: tuple[int, ...]) -> int:
    return sum(a < 0 <= b for a, b in pairwise(part))


@pytest.mark.parametrize(
    ("sound", "seconds", "rising"),
    [(sounds.listening, 0.28, True), (sounds.stopped, 0.42, False)],
    ids=["listening", "stopped"],
)
def test_a_sound_glides_quietly_and_starts_and_ends_without_a_click(
    sound: Callable[[], bytes], seconds: float, rising: bool
) -> None:
    played = samples(sound())
    peak = max(map(abs, played))
    assert len(played) == int(seconds * sounds.RATE)
    assert peak == round(sounds.LOUDNESS * 32767)
    assert max(abs(played[0]), abs(played[-1])) < peak * 0.05
    half = len(played) // 2
    assert (crossings(played[half:]) > crossings(played[:half])) is rising
