"""Saving a finished recording as a WAV file."""
from __future__ import annotations

import datetime
import os
import wave
from pathlib import Path

import numpy as np

from . import paths

SAMPLE_RATE = 16000


def to_int16(samples: np.ndarray) -> np.ndarray:
    """Float audio (-1..1) as 16-bit integers, clipped so loud peaks do not wrap around."""
    scaled = np.rint(np.asarray(samples, dtype=np.float32) * 32767)
    return np.clip(scaled, -32767, 32767).astype(np.int16)


def save_wav(samples: np.ndarray, folder: Path | str | None = None, when: datetime.datetime | None = None) -> Path:
    """Write 16 kHz mono 16-bit ``samples`` into ``folder`` (default: the Audio folder) and return the new path.

    The file appears all at once (written under a temporary name, then renamed) and an existing file is never
    replaced: a second save in the same second gets ``_2`` after its name.
    """
    samples = np.asarray(samples)
    if samples.dtype != np.int16:
        raise TypeError(f"Recordings are saved as int16 samples, got {samples.dtype}. Use to_int16() on float audio.")
    if samples.size == 0:
        raise ValueError("There is no audio to save.")
    folder = Path(folder) if folder is not None else paths.audio_dir()
    folder.mkdir(parents=True, exist_ok=True)
    stem = (when or datetime.datetime.now()).strftime("AUTT_Audio_%Y%m%d-%H%M%S")

    temp = folder / f".{stem}.{os.getpid()}.part"
    try:
        with wave.open(str(temp), "wb") as clip:
            clip.setnchannels(1)
            clip.setsampwidth(2)
            clip.setframerate(SAMPLE_RATE)
            clip.writeframes(samples.reshape(-1).tobytes())
        for attempt in range(1, 1000):
            target = folder / (f"{stem}.wav" if attempt == 1 else f"{stem}_{attempt}.wav")
            try:
                if target.exists():
                    continue
                temp.rename(target)  # fails on Windows if the name was taken meanwhile; then we try the next one
                return target
            except FileExistsError:
                continue
        raise OSError(f"Could not find a free file name for {stem} in {folder}")
    finally:
        temp.unlink(missing_ok=True)
