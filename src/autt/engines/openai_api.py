"""OpenAI API: optional and ONLINE. The audio is sent to OpenAI, so it never runs without the user's say-so."""
from __future__ import annotations

import io
import os
import wave
from typing import Callable, Mapping

import numpy as np

from autt import offline
from autt.languages import AUTO

from .base import MIN_SAMPLES, SAMPLE_RATE, EngineUnavailable, TranscriptionError, not_loaded, prepare_audio

DEFAULT_BASE_URL = "https://api.openai.com/v1"
MODEL = "whisper-1"


def _make_client(api_key: str, base_url: str):
    from openai import OpenAI

    return OpenAI(api_key=api_key, base_url=base_url)


def _wav_bytes(samples: np.ndarray) -> bytes:
    pcm = (np.clip(samples, -1.0, 1.0) * 32767).astype("<i2")
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as clip:
        clip.setnchannels(1)
        clip.setsampwidth(2)
        clip.setframerate(SAMPLE_RATE)
        clip.writeframes(pcm.tobytes())
    return buffer.getvalue()


class OpenAIApiEngine:
    name = "openai-api"
    supports_language_hint = True
    online = True

    def __init__(
        self,
        model_id: str | None = None,
        client_factory: Callable[[str, str], object] = _make_client,
        env: Mapping[str, str] | None = None,
    ):
        self.model_id = model_id
        self._client_factory = client_factory
        self._env = os.environ if env is None else env
        self._confirmed = False
        self._key = ""
        self._client = None

    def confirm_online(self) -> None:
        """The user has agreed, in this app run, that their audio is sent to OpenAI."""
        self._confirmed = True

    def load(self, progress: Callable[[str], None] | None = None) -> None:
        if not self._confirmed:
            raise EngineUnavailable(
                self.name, "this engine sends your audio to OpenAI. Please confirm that before it can be used."
            )
        key = self._env.get("OPENAI_API_KEY", "").strip()
        if not key:
            raise EngineUnavailable(
                self.name, "set the OPENAI_API_KEY environment variable first. AUTT never saves your key to a file."
            )
        self._key = key
        self._client = self._client_factory(key, self._env.get("OPENAI_API_BASE") or DEFAULT_BASE_URL)

    def transcribe(self, audio: np.ndarray, language: str | None = None) -> str:
        if self._client is None:
            raise not_loaded(self.name)
        samples = prepare_audio(audio)
        if len(samples) < MIN_SAMPLES:
            return ""
        request = {"model": MODEL, "file": ("audio.wav", _wav_bytes(samples), "audio/wav")}
        if language not in (None, "", AUTO):
            request["language"] = language
        try:
            with offline.allow_network("OpenAI API transcription (audio is sent to OpenAI)"):
                response = self._client.audio.transcriptions.create(**request)
        except Exception as exc:
            message = str(exc)
            if self._key:
                message = message.replace(self._key, "[REDACTED]")
            raise TranscriptionError(f"OpenAI request failed: {message}") from exc
        return str(response.text).strip()

    def start_session(self) -> None:
        pass

    def close(self) -> None:
        self._client = None
        self._key = ""
