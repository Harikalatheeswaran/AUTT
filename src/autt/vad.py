"""Voice Activity Detection (VAD): trim silence out of recorded audio.

Uses Silero VAD (a tiny neural model) to locate the stretches of a recording
that actually contain speech and drop everything else. Removing silence before
transcription cuts CPU time and latency and gives cleaner chunk boundaries -
the same speech segments this module finds are the natural unit a future
streaming pipeline would feed to Whisper one at a time.

The public entry point is `trim_silence(wav_bytes)`; it is intentionally
best-effort: callers can fall back to the original audio if VADError is raised
(e.g. the optional dependency isn't installed) so recording never hard-fails.
"""
from __future__ import annotations

import io
import wave
from typing import List, Tuple

# Silero operates on 16 kHz (or 8 kHz) mono audio; we detect at 16 kHz but
# always slice the *original* full-quality PCM so transcription quality is kept.
_VAD_SAMPLE_RATE = 16000


class VADError(Exception):
    """Raised when voice-activity detection cannot run."""


_model = None


def _load_model():
    global _model
    if _model is not None:
        return _model
    try:
        from silero_vad import load_silero_vad
    except ImportError as exc:
        raise VADError("Missing dependency: install silero-vad") from exc
    try:
        _model = load_silero_vad()
    except Exception as exc:  # network/model-load failure
        raise VADError("Unable to load the Silero VAD model.") from exc
    return _model


def _read_wav(wav_bytes: bytes) -> Tuple[bytes, int, int, int]:
    with wave.open(io.BytesIO(wav_bytes), "rb") as wav_file:
        channels = wav_file.getnchannels()
        sample_width = wav_file.getsampwidth()
        sample_rate = wav_file.getframerate()
        pcm = wav_file.readframes(wav_file.getnframes())
    return pcm, sample_rate, channels, sample_width


def _wav_from_pcm(pcm_bytes: bytes, sample_rate: int, channels: int, sample_width: int) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav_file:
        wav_file.setnchannels(channels)
        wav_file.setsampwidth(sample_width)
        wav_file.setframerate(sample_rate)
        wav_file.writeframes(pcm_bytes)
    return buffer.getvalue()


def _resample_mono(mono_f32, orig_sr: int, target_sr: int):
    import numpy as np

    if orig_sr == target_sr or mono_f32.shape[0] == 0:
        return mono_f32
    target_len = int(round(mono_f32.shape[0] * target_sr / orig_sr))
    if target_len <= 0:
        return mono_f32[:0]
    old_idx = np.linspace(0.0, 1.0, num=mono_f32.shape[0], endpoint=False)
    new_idx = np.linspace(0.0, 1.0, num=target_len, endpoint=False)
    return np.interp(new_idx, old_idx, mono_f32).astype(np.float32)


def trim_silence(wav_bytes: bytes, threshold: float = 0.5) -> bytes:
    """Return a new WAV containing only the speech regions of `wav_bytes`.

    The original sample rate, channel count and bit depth are preserved; only
    silent frames are removed. If no speech is detected the original audio is
    returned unchanged so nothing is ever lost. Raises VADError if the VAD
    dependency/model is unavailable.
    """
    import numpy as np

    pcm, sample_rate, channels, sample_width = _read_wav(wav_bytes)
    if sample_width != 2 or not pcm:
        # Only 16-bit PCM is produced by our recorder; bail out safely otherwise.
        return wav_bytes

    samples = np.frombuffer(pcm, dtype=np.int16).reshape(-1, channels)
    mono_f32 = samples.astype(np.float32).mean(axis=1) / 32768.0
    detect_f32 = _resample_mono(mono_f32, sample_rate, _VAD_SAMPLE_RATE)

    model = _load_model()
    try:
        import torch
        from silero_vad import get_speech_timestamps
    except ImportError as exc:
        raise VADError("Missing dependency: install silero-vad") from exc

    speech = get_speech_timestamps(
        torch.from_numpy(detect_f32),
        model,
        sampling_rate=_VAD_SAMPLE_RATE,
        threshold=threshold,
    )
    if not speech:
        return wav_bytes

    # Map detection-rate sample indices back onto the original frame grid.
    scale = sample_rate / _VAD_SAMPLE_RATE
    total_frames = samples.shape[0]
    segments: List = []
    for region in speech:
        start = max(0, int(region["start"] * scale))
        end = min(total_frames, int(region["end"] * scale))
        if end > start:
            segments.append(samples[start:end])

    if not segments:
        return wav_bytes

    kept = np.concatenate(segments, axis=0).astype(np.int16).tobytes()
    return _wav_from_pcm(kept, sample_rate, channels, sample_width)
