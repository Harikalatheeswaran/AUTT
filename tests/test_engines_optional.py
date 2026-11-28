from __future__ import annotations

import io
import types
import wave
from pathlib import Path

import numpy as np
import pytest

from autt import models, offline
from autt.engines import registry
from autt.engines.base import Engine, EngineUnavailable, TranscriptionError
from autt.engines.openai_api import OpenAIApiEngine
from autt.engines.openai_whisper import OpenAIWhisperEngine

ONE_SECOND = np.full(16000, 0.1, dtype=np.float32)
FAKE_KEY = "sk-test-0123456789abcdef"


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


# --- openai-whisper (optional, offline) ---

class FakeTorchWhisper:
    def __init__(self, text="  hello world "):
        self.text = text
        self.calls: list[tuple[np.ndarray, dict]] = []

    def transcribe(self, audio, **kwargs):
        self.calls.append((audio, kwargs))
        return {"text": self.text, "language": "en"}


def whisper_engine(fake, model_id=None):
    install(model_id or "openai-whisper-small")
    engine = OpenAIWhisperEngine(model_id=model_id, loader=lambda path: fake)
    engine.load()
    return engine


def test_openai_whisper_loads_the_checkpoint_file_and_stays_offline():
    folder = install("openai-whisper-small")
    offline.enforce()
    seen = {}

    def loader(path):
        seen["path"], seen["network"] = path, offline.network_allowed()
        return FakeTorchWhisper()

    OpenAIWhisperEngine(loader=loader).load()
    assert seen == {"path": folder / "small.pt", "network": False}


def test_openai_whisper_without_a_model_tells_the_user_how_to_get_it():
    with pytest.raises(EngineUnavailable, match="autt setup --model openai-whisper-small"):
        OpenAIWhisperEngine(loader=lambda path: FakeTorchWhisper()).load()


def test_openai_whisper_takes_memory_audio_directly_without_ffmpeg_or_a_temp_file():
    fake = FakeTorchWhisper()
    engine = whisper_engine(fake)
    assert engine.transcribe(ONE_SECOND, language="en") == "hello world"
    audio, kwargs = fake.calls[0]
    assert audio.dtype == np.float32 and len(audio) == 16000
    assert kwargs["language"] == "en" and kwargs["fp16"] is False and kwargs["condition_on_previous_text"] is False


@pytest.mark.parametrize("asked", [None, "", "auto"])
def test_openai_whisper_auto_language_lets_the_model_decide(asked):
    fake = FakeTorchWhisper()
    whisper_engine(fake).transcribe(ONE_SECOND, language=asked)
    assert fake.calls[0][1]["language"] is None


def test_openai_whisper_skips_clips_too_short_to_hold_speech_and_needs_load():
    fake = FakeTorchWhisper()
    engine = whisper_engine(fake)
    assert engine.transcribe(np.zeros(100, dtype=np.float32)) == "" and fake.calls == []
    engine.close()
    with pytest.raises(EngineUnavailable, match="not loaded"):
        engine.transcribe(ONE_SECOND)


def test_registry_builds_openai_whisper_without_importing_torch():
    engine = registry.get_engine("openai-whisper", module_exists=lambda module: True)
    assert isinstance(engine, Engine) and engine.name == "openai-whisper"


# --- OpenAI API (optional, ONLINE) ---

class FakeClient:
    def __init__(self, text="  from the cloud ", error: Exception | None = None):
        self.calls: list[dict] = []
        self.text, self.error = text, error
        self.audio = types.SimpleNamespace(transcriptions=types.SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.calls.append({**kwargs, "network_allowed": offline.network_allowed()})
        if self.error:
            raise self.error
        return types.SimpleNamespace(text=self.text)


def api_engine(client=None, env=None, confirm=True):
    made = []

    def factory(api_key, base_url):
        made.append((api_key, base_url))
        return client or FakeClient()

    engine = OpenAIApiEngine(client_factory=factory, env={"OPENAI_API_KEY": FAKE_KEY} if env is None else env)
    if confirm:
        engine.confirm_online()
    return engine, made


def test_the_api_engine_is_online_and_never_runs_without_the_users_confirmation():
    engine, made = api_engine(confirm=False)
    assert engine.online is True
    with pytest.raises(EngineUnavailable, match="confirm"):
        engine.load()
    assert made == []


def test_the_api_engine_needs_a_key_and_never_asks_for_it_in_a_file():
    engine, made = api_engine(env={})
    with pytest.raises(EngineUnavailable, match="OPENAI_API_KEY"):
        engine.load()
    assert made == []


def test_the_api_call_sends_a_16khz_mono_wav_and_is_the_only_time_the_network_opens():
    offline.enforce()
    client = FakeClient()
    engine, _ = api_engine(client)
    engine.load()
    assert offline.network_allowed() is False  # loading the client is not an online action
    assert engine.transcribe(ONE_SECOND, language="en") == "from the cloud"
    call = client.calls[0]
    assert call["network_allowed"] is True and offline.network_allowed() is False
    assert call["model"] == "whisper-1" and call["language"] == "en"
    name, payload, mime = call["file"]
    with wave.open(io.BytesIO(payload)) as clip:
        assert (clip.getframerate(), clip.getnchannels(), clip.getsampwidth(), clip.getnframes()) == (16000, 1, 2, 16000)
    assert name.endswith(".wav") and mime == "audio/wav"
    assert "OpenAI" in offline.last_online_action().reason


@pytest.mark.parametrize("asked", [None, "", "auto"])
def test_the_api_engine_omits_the_language_when_it_is_auto(asked):
    client = FakeClient()
    engine, _ = api_engine(client)
    engine.load()
    engine.transcribe(ONE_SECOND, language=asked)
    assert "language" not in client.calls[0]


def test_the_api_base_url_can_be_overridden_by_environment_like_before():
    engine, made = api_engine(env={"OPENAI_API_KEY": FAKE_KEY, "OPENAI_API_BASE": "http://127.0.0.1:9/v1"})
    engine.load()
    assert made == [(FAKE_KEY, "http://127.0.0.1:9/v1")]
    engine, made = api_engine()
    engine.load()
    assert made == [(FAKE_KEY, "https://api.openai.com/v1")]


def test_an_api_failure_is_a_transcription_error_that_never_leaks_the_key():
    client = FakeClient(error=RuntimeError(f"401 Incorrect API key provided: {FAKE_KEY}"))
    engine, _ = api_engine(client)
    engine.load()
    with pytest.raises(TranscriptionError) as caught:
        engine.transcribe(ONE_SECOND)
    assert FAKE_KEY not in str(caught.value) and "401" in str(caught.value)


def test_the_api_engine_sends_nothing_for_clips_too_short_to_hold_speech():
    client = FakeClient()
    engine, _ = api_engine(client)
    engine.load()
    assert engine.transcribe(np.zeros(100, dtype=np.float32)) == "" and client.calls == []


def test_registry_builds_the_api_engine_and_marks_it_online():
    engine = registry.get_engine("api", module_exists=lambda module: True)
    assert isinstance(engine, Engine) and engine.online is True
