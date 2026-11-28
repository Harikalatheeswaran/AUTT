from __future__ import annotations

import types
from pathlib import Path

import numpy as np
import pytest

from autt import models, offline
from autt.engines import registry
from autt.engines.base import Engine, EngineUnavailable, prepare_audio
from autt.engines.faster_whisper import FasterWhisperEngine
from autt.engines.parakeet import ParakeetEngine

ONE_SECOND = np.full(16000, 0.1, dtype=np.float32)


@pytest.fixture(autouse=True)
def models_root(monkeypatch, tmp_path):
    monkeypatch.setenv("AUTT_MODELS_DIR", str(tmp_path / "models"))
    return tmp_path / "models"


def install(model_id: str) -> Path:
    spec = models.get_spec(model_id)
    folder = models.model_path(spec)
    folder.mkdir(parents=True)
    for name in spec.required_files:
        (folder / name).write_bytes(b"x")
    return folder


class FakeParakeet:
    def __init__(self, text="  hello world "):
        self.text = text
        self.calls: list[tuple[np.ndarray, int]] = []

    def recognize(self, audio, sample_rate):
        self.calls.append((audio, sample_rate))
        return self.text


class FakeWhisper:
    def __init__(self, texts=("  hello", " world "), language="en", probability=0.97):
        self.texts, self.language, self.probability = texts, language, probability
        self.calls: list[dict] = []

    def transcribe(self, audio, **kwargs):
        self.calls.append(kwargs)
        segments = [types.SimpleNamespace(text=text) for text in self.texts]
        info = types.SimpleNamespace(language=self.language, language_probability=self.probability)
        return iter(segments), info


# --- shared audio rules ---

def test_prepare_audio_flattens_to_contiguous_float32():
    audio = prepare_audio(np.zeros((16000, 1), dtype=np.float64))
    assert audio.dtype == np.float32 and audio.shape == (16000,) and audio.flags.c_contiguous


def test_prepare_audio_rejects_integer_samples_instead_of_silently_mis_scaling():
    with pytest.raises(TypeError, match="float"):
        prepare_audio(np.zeros(16000, dtype=np.int16))


# --- Parakeet ---

def test_parakeet_loads_from_the_downloaded_folder_and_stays_offline():
    folder = install("parakeet-v3-int8")
    offline.enforce()
    seen = {}

    def loader(path):
        seen["path"], seen["network"] = path, offline.network_allowed()
        return FakeParakeet()

    ParakeetEngine(loader=loader).load()
    assert seen == {"path": folder, "network": False}


def test_parakeet_without_a_model_tells_the_user_how_to_get_it():
    with pytest.raises(EngineUnavailable, match="autt setup"):
        ParakeetEngine(loader=lambda path: FakeParakeet()).load()


def test_parakeet_transcribes_in_memory_audio_at_16khz_and_tidies_the_text():
    install("parakeet-v3-int8")
    fake = FakeParakeet()
    engine = ParakeetEngine(loader=lambda path: fake)
    engine.load()
    assert engine.transcribe(ONE_SECOND, language="ta") == "hello world"  # hint is ignored, not an error
    audio, rate = fake.calls[0]
    assert rate == 16000 and audio.dtype == np.float32 and len(audio) == 16000
    assert engine.supports_language_hint is False


def test_parakeet_skips_clips_too_short_to_hold_speech():
    install("parakeet-v3-int8")
    fake = FakeParakeet()
    engine = ParakeetEngine(loader=lambda path: fake)
    engine.load()
    assert engine.transcribe(np.zeros(1, dtype=np.float32)) == ""
    assert engine.transcribe(np.zeros(0, dtype=np.float32)) == ""
    assert fake.calls == []


def test_parakeet_refuses_to_transcribe_before_load_and_after_close():
    install("parakeet-v3-int8")
    engine = ParakeetEngine(loader=lambda path: FakeParakeet())
    with pytest.raises(EngineUnavailable, match="not loaded"):
        engine.transcribe(ONE_SECOND)
    engine.load()
    engine.close()
    with pytest.raises(EngineUnavailable, match="not loaded"):
        engine.transcribe(ONE_SECOND)


# --- faster-whisper ---

def whisper_engine(fake, model_id=None):
    install(model_id or "faster-whisper-small")
    engine = FasterWhisperEngine(model_id=model_id, loader=lambda path: fake)
    engine.load()
    return engine


def test_faster_whisper_uses_the_fast_settings_and_the_language_hint():
    fake = FakeWhisper()
    engine = whisper_engine(fake)
    assert engine.transcribe(ONE_SECOND, language="en") == "hello world"
    call = fake.calls[0]
    assert call["language"] == "en" and call["beam_size"] == 1
    assert call["vad_filter"] is False and call["condition_on_previous_text"] is False
    assert engine.supports_language_hint is True


def test_faster_whisper_loads_the_folder_of_the_model_it_was_asked_for():
    folder = install("faster-whisper-base")
    seen = []
    FasterWhisperEngine(model_id="faster-whisper-base", loader=lambda path: seen.append(path) or FakeWhisper()).load()
    assert seen == [folder]


def test_faster_whisper_rejects_a_model_that_belongs_to_another_engine():
    with pytest.raises(EngineUnavailable, match="parakeet-v3-int8"):
        FasterWhisperEngine(model_id="parakeet-v3-int8", loader=lambda path: FakeWhisper()).load()


def test_faster_whisper_without_a_model_tells_the_user_how_to_get_it():
    with pytest.raises(EngineUnavailable, match="autt setup --model faster-whisper-small"):
        FasterWhisperEngine(loader=lambda path: FakeWhisper()).load()


def test_auto_language_is_detected_once_then_pinned_for_the_session():
    fake = FakeWhisper(language="ta", probability=0.95)
    engine = whisper_engine(fake)
    engine.transcribe(ONE_SECOND)  # auto: detect
    engine.transcribe(ONE_SECOND, language="auto")  # the settings value "auto" means the same
    assert [call["language"] for call in fake.calls] == [None, "ta"]
    assert engine.detected_language == "ta"


def test_an_unsure_detection_is_not_pinned():
    fake = FakeWhisper(language="de", probability=0.4)
    engine = whisper_engine(fake)
    engine.transcribe(ONE_SECOND)
    engine.transcribe(ONE_SECOND)
    assert [call["language"] for call in fake.calls] == [None, None]
    assert engine.detected_language is None


def test_a_new_session_forgets_the_pinned_language():
    fake = FakeWhisper(language="hi", probability=0.9)
    engine = whisper_engine(fake)
    engine.transcribe(ONE_SECOND)
    engine.start_session()
    engine.transcribe(ONE_SECOND)
    assert [call["language"] for call in fake.calls] == [None, None]


def test_an_explicit_language_always_wins_over_the_pinned_one():
    fake = FakeWhisper(language="hi", probability=0.9)
    engine = whisper_engine(fake)
    engine.transcribe(ONE_SECOND)
    engine.transcribe(ONE_SECOND, language="en")
    assert [call["language"] for call in fake.calls] == [None, "en"]


def test_faster_whisper_skips_clips_too_short_to_hold_speech():
    fake = FakeWhisper()
    engine = whisper_engine(fake)
    assert engine.transcribe(np.zeros(100, dtype=np.float32)) == ""
    assert fake.calls == []


# --- registry wiring ---

@pytest.mark.parametrize("name", ["parakeet", "faster-whisper"])
def test_registry_creates_engines_that_satisfy_the_protocol(name):
    engine = registry.get_engine(name)
    assert isinstance(engine, Engine) and engine.name == name


def test_registry_passes_the_chosen_model_to_the_engine():
    assert registry.get_engine("faster-whisper", model_id="faster-whisper-base").model_id == "faster-whisper-base"
