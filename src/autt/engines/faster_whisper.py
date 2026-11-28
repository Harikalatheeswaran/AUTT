"""faster-whisper (CTranslate2, int8): offline, 100 languages, slower than Parakeet. Pick it for Tamil, Hindi and more."""
from __future__ import annotations

from pathlib import Path
from typing import Callable

import numpy as np

from autt.languages import AUTO

from .base import MIN_SAMPLES, locate_model, not_loaded, prepare_audio

# Auto-detection on a short clip can be wrong; only trust (and pin) a confident answer.
PIN_CONFIDENCE = 0.7


def _load_whisper_model(folder: Path):
    from faster_whisper import WhisperModel

    return WhisperModel(str(folder), device="cpu", compute_type="int8", local_files_only=True)


class FasterWhisperEngine:
    name = "faster-whisper"
    supports_language_hint = True

    def __init__(self, model_id: str | None = None, loader: Callable[[Path], object] = _load_whisper_model):
        self.model_id = model_id
        self._loader = loader
        self._model = None
        self.detected_language: str | None = None

    def load(self, progress: Callable[[str], None] | None = None) -> None:
        spec, folder = locate_model(self.name, self.model_id)
        if progress:
            progress(f"Loading {spec.label}")
        self._model = self._loader(folder)

    def transcribe(self, audio: np.ndarray, language: str | None = None) -> str:
        if self._model is None:
            raise not_loaded(self.name)
        samples = prepare_audio(audio)
        if len(samples) < MIN_SAMPLES:
            return ""

        asked = None if language in (None, "", AUTO) else language
        chosen = asked or self.detected_language
        segments, info = self._model.transcribe(
            samples,
            language=chosen,
            beam_size=1,
            vad_filter=False,  # our own VAD has already cut the audio into speech
            condition_on_previous_text=False,
        )
        text = " ".join(segment.text.strip() for segment in segments).strip()

        # Auto-detect costs 0.5-2 s per call (measured), so detect once, then reuse the answer.
        if chosen is None and info.language_probability >= PIN_CONFIDENCE:
            self.detected_language = info.language
        return text

    def start_session(self) -> None:
        self.detected_language = None

    def close(self) -> None:
        self._model = None
