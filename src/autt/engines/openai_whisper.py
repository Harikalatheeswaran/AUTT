"""openai-whisper (PyTorch): an optional offline fallback. It needs torch (about 627 MB), installed on request."""
from __future__ import annotations

from pathlib import Path
from typing import Callable

import numpy as np

from autt.languages import AUTO

from .base import MIN_SAMPLES, locate_model, not_loaded, prepare_audio


def _load_checkpoint(path: Path):
    import whisper  # imports torch, which takes several seconds

    return whisper.load_model(str(path), device="cpu")


class OpenAIWhisperEngine:
    name = "openai-whisper"
    supports_language_hint = True

    def __init__(self, model_id: str | None = None, loader: Callable[[Path], object] = _load_checkpoint):
        self.model_id = model_id
        self._loader = loader
        self._model = None

    def load(self, progress: Callable[[str], None] | None = None) -> None:
        spec, folder = locate_model(self.name, self.model_id)
        if progress:
            progress(f"Loading {spec.label}")
        # A path (not a model name) makes the library read the file instead of downloading it.
        self._model = self._loader(folder / spec.required_files[0])

    def transcribe(self, audio: np.ndarray, language: str | None = None) -> str:
        if self._model is None:
            raise not_loaded(self.name)
        samples = prepare_audio(audio)
        if len(samples) < MIN_SAMPLES:
            return ""
        asked = None if language in (None, "", AUTO) else language
        result = self._model.transcribe(samples, language=asked, fp16=False, condition_on_previous_text=False)
        return str(result.get("text", "")).strip()

    def start_session(self) -> None:
        pass

    def close(self) -> None:
        self._model = None
