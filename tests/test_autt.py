from __future__ import annotations

import datetime
import sys
import threading
from pathlib import Path

root = Path(__file__).resolve().parent.parent
src_path = root / "src"
if str(src_path) not in sys.path:
    sys.path.insert(0, str(src_path))

from autt.audio import has_max_time_elapsed
from autt.main import format_save_filename, parse_args
from autt.vad import trim_silence


def test_format_save_filename():
    timestamp = datetime.datetime(2026, 7, 19, 15, 42, 7)
    assert format_save_filename(timestamp) == "transcript-20260719-154207.txt"


def test_has_max_time_elapsed_false():
    start_time = 0.0
    assert not has_max_time_elapsed(start_time, 10, current_time=5.0)


def test_has_max_time_elapsed_true():
    start_time = 0.0
    assert has_max_time_elapsed(start_time, 10, current_time=10.0)


def test_parse_args_accepts_uv_argument_separator():
    args = parse_args(["--", "--max-seconds", "1200"])
    assert args.max_seconds == 1200


def test_stop_event_can_be_set():
    event = threading.Event()
    assert not event.is_set()
    event.set()
    assert event.is_set()


def _make_wav(pcm: bytes, sample_rate: int = 48000, channels: int = 1) -> bytes:
    import io
    import wave

    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav_file:
        wav_file.setnchannels(channels)
        wav_file.setsampwidth(2)
        wav_file.setframerate(sample_rate)
        wav_file.writeframes(pcm)
    return buffer.getvalue()


def test_trim_silence_empty_audio_returns_input_unchanged():
    # Empty PCM takes the safe early-return path without loading the VAD model.
    wav_bytes = _make_wav(b"")
    assert trim_silence(wav_bytes) == wav_bytes
