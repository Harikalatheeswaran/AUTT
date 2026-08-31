"""Live (streaming) transcription: transcribe speech as it is spoken.

Where the batch path records everything, stops, then transcribes one big WAV,
this path turns the microphone into a continuous stream and uses Silero VAD to
cut it into utterance-sized chunks at natural pauses. Each finished utterance is
transcribed immediately and appended to a growing transcript, so text appears
shortly after you stop speaking instead of only at the very end.

Pipeline
    producer thread            this thread (segment + transcribe)
    ---------------            --------------------------------
    mic.record() -> audio_q -> VAD segmenter -> Whisper -> on_update(text)

A single producer thread keeps capturing audio into a queue while the main
thread segments and transcribes, so no audio is dropped while Whisper (which is
slow) works on a chunk. Transcribing inline (rather than in yet another thread)
keeps transcript ordering and UI updates single-threaded and simple.
"""
from __future__ import annotations

import queue
import threading
import time
from typing import Callable, List, Optional, Tuple

from .audio import AudioDeviceOption, AudioError, _wav_from_pcm, resolve_capture_device
from .transcriber import Transcriber, TranscriptionError
from .vad import VADError, _resample_mono

# Silero VADIterator consumes fixed 512-sample windows at 16 kHz.
_VAD_SAMPLE_RATE = 16000
_VAD_WINDOW = 512

_SENTINEL = object()


def _load_vad_iterator():
    try:
        from silero_vad import VADIterator, load_silero_vad
    except ImportError as exc:
        raise VADError("Missing dependency: install silero-vad") from exc
    try:
        model = load_silero_vad()
    except Exception as exc:
        raise VADError("Unable to load the Silero VAD model.") from exc
    return VADIterator(model, sampling_rate=_VAD_SAMPLE_RATE)


def stream_transcribe(
    stop_event: threading.Event,
    max_seconds: int,
    transcriber: Transcriber,
    *,
    source: str = "microphone",
    device_option: Optional[AudioDeviceOption] = None,
    on_update: Optional[Callable[[str], None]] = None,
    on_status: Optional[Callable[[str], None]] = None,
) -> Tuple[bytes, str, float]:
    """Capture and transcribe live until stop_event is set or max_seconds passes.

    on_update(full_text) is called (from this thread) whenever a new utterance
    has been transcribed. on_status(message) reports transient state such as
    "listening" / "transcribing". Returns (full_wav_bytes, transcript, duration)
    where full_wav_bytes is the complete recording (for optional saving).
    """
    try:
        import numpy as np
        import torch
    except ImportError as exc:
        raise AudioError("Missing dependency: install numpy and torch") from exc

    vad_iter = _load_vad_iterator()

    mic, channels, sample_rate, kind = resolve_capture_device(source, device_option)
    blocksize = max(1, int(sample_rate * 0.05))
    audio_q: "queue.Queue" = queue.Queue()

    def producer() -> None:
        start = time.monotonic()
        try:
            with mic.recorder(samplerate=sample_rate, channels=channels, blocksize=blocksize) as recorder:
                while not stop_event.is_set() and (time.monotonic() - start) < max_seconds:
                    audio_q.put(recorder.record(numframes=blocksize))
        except Exception:  # surfaced to the main loop via the sentinel below
            pass
        finally:
            audio_q.put(_SENTINEL)

    producer_thread = threading.Thread(target=producer, daemon=True)
    start_time = time.monotonic()
    producer_thread.start()

    full_frames: List = []  # every captured block, for the final saved WAV
    seg_frames: List = []  # original-rate int16 frames of the current utterance
    resample_buf = np.empty(0, dtype=np.float32)
    speech_active = False
    parts: List[str] = []

    def to_int16(block) -> "np.ndarray":
        return np.clip(block * 32767.0, -32768, 32767).astype(np.int16)

    def flush_segment() -> None:
        nonlocal seg_frames
        if not seg_frames:
            return
        pcm = np.concatenate(seg_frames, axis=0).astype(np.int16).tobytes()
        seg_frames = []
        wav = _wav_from_pcm(pcm, sample_rate, channels)
        if on_status:
            on_status("Transcribing latest utterance...")
        try:
            text = transcriber.transcribe(wav)
        except TranscriptionError:
            text = ""
        if text:
            parts.append(text)
            if on_update:
                on_update(" ".join(parts))
        if on_status:
            on_status("Listening...")

    if on_status:
        on_status("Listening...")

    while True:
        block = audio_q.get()
        if block is _SENTINEL:
            break

        int16_block = to_int16(block)
        full_frames.append(int16_block)
        if speech_active:
            seg_frames.append(int16_block)

        mono = block.mean(axis=1).astype(np.float32) if block.ndim > 1 else block.astype(np.float32)
        resample_buf = np.concatenate([resample_buf, _resample_mono(mono, sample_rate, _VAD_SAMPLE_RATE)])

        while resample_buf.shape[0] >= _VAD_WINDOW:
            window = resample_buf[:_VAD_WINDOW]
            resample_buf = resample_buf[_VAD_WINDOW:]
            event = vad_iter(torch.from_numpy(window), return_seconds=False)
            if not event:
                continue
            if "start" in event and not speech_active:
                speech_active = True
                # Backfill from the most recent block so the utterance's onset
                # isn't clipped (VADIterator already applies speech padding).
                seg_frames = [int16_block]
            if "end" in event and speech_active:
                speech_active = False
                flush_segment()

    producer_thread.join(timeout=1.0)
    vad_iter.reset_states()

    # Any speech still open when recording stopped (no trailing silence to
    # close it) is transcribed as the final utterance.
    if speech_active or seg_frames:
        flush_segment()

    duration = time.monotonic() - start_time
    if not full_frames:
        raise AudioError("No audio was captured.")

    full_pcm = np.concatenate(full_frames, axis=0).astype(np.int16).tobytes()
    full_wav = _wav_from_pcm(full_pcm, sample_rate, channels)
    return full_wav, " ".join(parts).strip(), duration
