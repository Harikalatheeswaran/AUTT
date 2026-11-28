"""Parakeet V3 (NVIDIA, int8, ONNX): the default engine. Fast, offline, 25 European languages."""
from __future__ import annotations

from pathlib import Path
from typing import Callable

import numpy as np

from .base import MIN_SAMPLES, SAMPLE_RATE, locate_model, not_loaded, prepare_audio

_ONNX_ASR_NAME = "nemo-parakeet-tdt-0.6b-v3"


def _load_onnx_asr(folder: Path):
    import onnx_asr

    return onnx_asr.load_model(_ONNX_ASR_NAME, path=folder, quantization="int8")


class ParakeetEngine:
    name = "parakeet"
    supports_language_hint = False  # the model picks the language itself; a hint changes nothing (measured)

    def __init__(self, model_id: str | None = None, loader: Callable[[Path], object] = _load_onnx_asr):
        self.model_id = model_id
        self._loader = loader
        self._model = None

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
        return str(self._model.recognize(samples, sample_rate=SAMPLE_RATE)).strip()

    def start_session(self) -> None:
        pass

    def close(self) -> None:
        self._model = None
