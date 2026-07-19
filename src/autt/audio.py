from __future__ import annotations

import io
import time
import wave
import threading
from typing import Optional, Tuple


class AudioError(Exception):
    """Raised when audio capture fails."""


def _wav_from_pcm(pcm_bytes: bytes, sample_rate: int, channels: int) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wave_file:
        wave_file.setnchannels(channels)
        wave_file.setsampwidth(2)
        wave_file.setframerate(sample_rate)
        wave_file.writeframes(pcm_bytes)
    return buffer.getvalue()


def record_audio(
    stop_event: threading.Event,
    max_seconds: int,
    sample_rate: int = 16000,
    channels: int = 1,
) -> Tuple[bytes, float]:
    """Record from the default microphone until stop or max_seconds."""
    try:
        import sounddevice as sd
    except ImportError as exc:
        raise AudioError("Missing dependency: install sounddevice") from exc

    frames: list[bytes] = []
    start_time = time.monotonic()

    def callback(indata, _frame_count, _time_info, status):
        if status:
            return
        frames.append(indata.copy().tobytes())
        if stop_event.is_set():
            raise sd.CallbackStop()

    try:
        with sd.InputStream(
            samplerate=sample_rate,
            channels=channels,
            dtype="int16",
            callback=callback,
        ):
            while not stop_event.is_set() and (time.monotonic() - start_time) < max_seconds:
                time.sleep(0.05)
    except Exception as exc:
        raise AudioError(
            "Unable to record audio. Check microphone availability and permissions."
        ) from exc

    duration = time.monotonic() - start_time
    if not frames:
        raise AudioError("No audio was captured from the microphone.")

    pcm = b"".join(frames)
    wav_bytes = _wav_from_pcm(pcm, sample_rate, channels)
    return wav_bytes, duration


def has_max_time_elapsed(
    start_time: float, max_seconds: int, current_time: Optional[float] = None
) -> bool:
    now = current_time if current_time is not None else time.monotonic()
    return (now - start_time) >= max_seconds
