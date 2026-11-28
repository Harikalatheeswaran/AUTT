"""Shared test helpers (the tests folder is on sys.path, so test files can ``import helpers``)."""
from __future__ import annotations

import wave
from pathlib import Path

import numpy as np

DATA = Path(__file__).parent / "data"
SAMPLE_RATE = 16000


def read_clip(name: str) -> np.ndarray:
    """A test clip as 16 kHz mono float32."""
    with wave.open(str(DATA / name), "rb") as clip:
        rate, channels = clip.getframerate(), clip.getnchannels()
        samples = np.frombuffer(clip.readframes(clip.getnframes()), np.int16).reshape(-1, channels).mean(axis=1) / 32768
    count = int(len(samples) * SAMPLE_RATE / rate)
    positions = np.linspace(0, 1, count, endpoint=False)
    return np.interp(positions, np.linspace(0, 1, len(samples), endpoint=False), samples).astype(np.float32)
