from __future__ import annotations

import threading
import time
from typing import Iterator

import numpy as np

from .base import FRAME, AudioUnavailable


class FakeSource:
    """Plays a prepared float32 recording as if it were a microphone (for tests and demos)."""

    label = "Fake source"

    def __init__(self, audio: np.ndarray, *, pace_s: float = 0.0, fail_after_frames: int | None = None) -> None:
        self._audio = np.asarray(audio, dtype=np.float32).reshape(-1)
        self._pace_s = pace_s  # seconds to wait per frame: 0.032 plays at real speed
        self._fail_after = fail_after_frames
        self._closed = threading.Event()

    def frames(self) -> Iterator[np.ndarray]:
        padded = np.zeros(-(-len(self._audio) // FRAME) * FRAME, dtype=np.float32)
        padded[: len(self._audio)] = self._audio
        for number, start in enumerate(range(0, len(padded), FRAME)):
            if self._closed.is_set():
                return
            if self._fail_after is not None and number >= self._fail_after:
                raise AudioUnavailable("The audio device stopped delivering sound. Was it unplugged?")
            if self._pace_s:
                time.sleep(self._pace_s)
            yield padded[start : start + FRAME].copy()

    def close(self) -> None:
        self._closed.set()
