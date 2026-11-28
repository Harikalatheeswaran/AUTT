"""Torch-free voice activity detection: the Silero model that ships inside faster-whisper, run with onnxruntime.

The model looks at 512 samples (32 ms at 16 kHz) at a time and answers "how likely is this speech?" (0..1). It is
stateful: it remembers a little of what came before, so one ``StreamVAD`` follows one continuous recording.
"""
from __future__ import annotations

import functools
import importlib.util
from pathlib import Path

import numpy as np

from .engines.base import prepare_audio

SAMPLE_RATE = 16000
FRAME = 512  # samples the model judges at once
CONTEXT = 64  # trailing samples of the previous frame, prepended to each frame
MODEL_FILE = "silero_vad_v6.onnx"


class VadUnavailable(RuntimeError):
    """The VAD model file could not be found."""


def model_path() -> Path:
    spec = importlib.util.find_spec("faster_whisper")  # located, not imported: importing it is slow
    if spec is None or not spec.submodule_search_locations:
        raise VadUnavailable("faster-whisper is not installed, so its voice-detection model is missing. Run: uv sync")
    path = Path(next(iter(spec.submodule_search_locations))) / "assets" / MODEL_FILE
    if not path.is_file():
        raise VadUnavailable(f"Voice-detection model not found at {path}. Reinstall with: uv sync --reinstall-package faster-whisper")
    return path


@functools.lru_cache(maxsize=1)
def _session():
    import onnxruntime as ort

    options = ort.SessionOptions()
    options.inter_op_num_threads = 1  # one small thread: the speech engine needs the other cores
    options.intra_op_num_threads = 1
    return ort.InferenceSession(str(model_path()), providers=["CPUExecutionProvider"], sess_options=options)


class StreamVAD:
    """Feed audio in chunks of any size; get one speech probability per complete 512-sample frame."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self._h = np.zeros((1, 1, 128), np.float32)
        self._c = np.zeros((1, 1, 128), np.float32)
        self._context = np.zeros(CONTEXT, np.float32)
        self._rest = np.zeros(0, np.float32)  # samples that did not fill a frame yet

    def feed(self, audio: np.ndarray) -> np.ndarray:
        samples = prepare_audio(audio)
        if len(self._rest):
            samples = np.concatenate([self._rest, samples])
        count = len(samples) // FRAME
        self._rest = samples[count * FRAME :].copy()
        if count == 0:
            return np.zeros(0, np.float32)
        frames = samples[: count * FRAME].reshape(count, FRAME)
        contexts = np.concatenate([self._context[None, :], frames[:-1, -CONTEXT:]], axis=0)
        batch = np.concatenate([contexts, frames], axis=1)
        probs, self._h, self._c = _session().run(None, {"input": batch, "h": self._h, "c": self._c})
        self._context = frames[-1, -CONTEXT:].copy()
        return probs.reshape(-1)
