from __future__ import annotations

from typing import TYPE_CHECKING, Iterator, Protocol

from ..audio import AudioError
from ..vad_onnx import FRAME, SAMPLE_RATE

if TYPE_CHECKING:
    import numpy as np

__all__ = ["FRAME", "SAMPLE_RATE", "AudioSource", "AudioUnavailable"]


class AudioUnavailable(AudioError):
    """The audio device could not be opened, or stopped delivering sound. The message says what to check."""


class AudioSource(Protocol):
    """A stream of audio, already 16 kHz mono float32, cut into frames of exactly ``FRAME`` (512) samples."""

    label: str

    def frames(self) -> "Iterator[np.ndarray]":
        """Open the device and yield frames until ``close()`` is called. Raises ``AudioUnavailable`` on failure."""

    def close(self) -> None:
        """Ask ``frames()`` to finish. Safe to call from another thread, and more than once."""
