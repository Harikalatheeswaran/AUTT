"""The interface every transcription engine implements, plus the errors the app handles."""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Callable, Protocol, runtime_checkable

if TYPE_CHECKING:
    import numpy as np


class EngineUnavailable(Exception):
    """The engine cannot run right now; ``hint`` says what to do about it."""

    def __init__(self, name: str, hint: str):
        super().__init__(f"{name}: {hint}")
        self.name = name
        self.hint = hint


class TranscriptionError(Exception):
    """One transcription call failed. The recording can carry on; the message is safe to show."""


@runtime_checkable
class Engine(Protocol):
    name: str
    supports_language_hint: bool

    def load(self, progress: Callable[[str], None] | None = None) -> None:
        """Load the model into memory. Called once, in the background, when the app opens."""

    def transcribe(self, audio: "np.ndarray", language: str | None = None) -> str:
        """Turn 16 kHz mono float32 audio into text. ``language`` is a hint (None = let the engine decide)."""

    def start_session(self) -> None:
        """A new recording begins: forget anything learned from the last one (such as the detected language)."""

    def close(self) -> None:
        """Release the model."""


SAMPLE_RATE = 16000
MIN_SAMPLES = SAMPLE_RATE // 10  # under 0.1 s there is no speech, and some models crash on tiny input


def prepare_audio(audio: "np.ndarray") -> "np.ndarray":
    """Return ``audio`` as flat, contiguous float32 (-1..1). Integer samples are refused, not guessed at."""
    import numpy as np

    samples = np.asarray(audio)
    if samples.dtype.kind != "f":
        raise TypeError(f"Audio must be float samples between -1 and 1, got {samples.dtype}. Divide int16 audio by 32768.")
    return np.ascontiguousarray(samples.reshape(-1), dtype=np.float32)


def not_loaded(name: str) -> EngineUnavailable:
    return EngineUnavailable(name, "the model is not loaded yet. It loads when the app opens; wait for 'ready'.")


def locate_model(engine_name: str, model_id: str | None):
    """Find the downloaded model folder for an engine, or explain how to get it."""
    from autt import models, paths

    try:
        spec = models.spec_for(engine_name, model_id)
    except models.ModelError as exc:
        raise EngineUnavailable(engine_name, str(exc)) from exc
    if not models.is_downloaded(spec):
        raise EngineUnavailable(
            engine_name,
            f"{spec.label} is not downloaded yet ({spec.size_mb} MB). Run: {paths.cli_command()} setup --model {spec.id}",
        )
    return spec, models.model_path(spec)


@dataclass(frozen=True)
class EngineInfo:
    name: str
    label: str
    installed: bool  # the Python libraries it needs can be imported (models are tracked in models.py)
    size_mb: int  # extra disk space for those libraries beyond the core install (0 = included)
    online: bool  # True if audio leaves this computer
    supports_language_hint: bool
    install_extra: str | None  # the pyproject extra that provides it, if it is optional
    hint: str  # one plain sentence for the dropdown and the Info tab
