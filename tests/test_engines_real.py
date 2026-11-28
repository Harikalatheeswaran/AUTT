"""Real models, real audio. Skipped on a machine where the model has not been downloaded (``uv run autt setup``)."""
from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import pytest

from autt import models, offline
from autt.engines import registry
from helpers import read_clip

pytestmark = pytest.mark.slow

SHORT = "please send me the report today"
MEDIUM = "hello team i am testing the new transcription app and checking how quickly the text appears"


def words(text: str) -> str:
    return re.sub(r"[^a-z ]", "", text.lower()).strip()


def loaded_engine(name: str, model_id: str):
    if not models.is_downloaded(models.get_spec(model_id)):
        pytest.skip(f"{model_id} is not downloaded")
    offline.enforce()  # any attempt to reach the network would raise NetworkBlocked
    engine = registry.get_engine(name, model_id=model_id)
    engine.load()
    return engine


def test_parakeet_transcribes_the_reference_clips_offline():
    engine = loaded_engine("parakeet", "parakeet-v3-int8")
    assert words(engine.transcribe(read_clip("short_2s.wav"))) == SHORT
    assert words(engine.transcribe(read_clip("medium_5s.wav"))) == MEDIUM
    engine.close()


def test_parakeet_survives_the_inputs_that_crash_the_raw_library():
    engine = loaded_engine("parakeet", "parakeet-v3-int8")
    assert engine.transcribe(np.zeros(1, dtype=np.float32)) == ""
    assert engine.transcribe(np.zeros(0, dtype=np.float32)) == ""
    assert engine.transcribe(np.zeros(16000, dtype=np.float32)) == ""  # one second of silence


def test_faster_whisper_transcribes_with_a_hint_and_pins_the_detected_language():
    engine = loaded_engine("faster-whisper", "faster-whisper-small")
    clip = read_clip("medium_5s.wav")
    assert words(engine.transcribe(clip, language="en")) == MEDIUM
    assert engine.detected_language is None  # a hint is not a detection

    engine.start_session()
    assert words(engine.transcribe(clip, language="auto")) == MEDIUM
    assert engine.detected_language == "en"


def test_openai_whisper_runs_from_the_downloaded_checkpoint_without_ffmpeg():
    pytest.importorskip("whisper")  # only present after `uv sync --extra whisper-legacy`
    engine = loaded_engine("openai-whisper", "openai-whisper-base")
    assert words(engine.transcribe(read_clip("short_2s.wav"), language="en")) == SHORT
