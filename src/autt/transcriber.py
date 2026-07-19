from __future__ import annotations

import os
import tempfile
import warnings
from typing import Optional

warnings.filterwarnings(
    "ignore",
    message=r".*FP16 is not supported on CPU; using FP32 instead.*",
)


class TranscriptionError(Exception):
    """Raised when transcription cannot complete."""


class Transcriber:
    def __init__(self, engine: str = "offline", model: Optional[str] = None):
        self.engine = engine.lower()
        self.model = model

    def transcribe(self, wav_bytes: bytes) -> str:
        if self.engine == "offline":
            return self._transcribe_offline(wav_bytes)
        if self.engine == "api":
            return self._transcribe_api(wav_bytes)
        raise TranscriptionError(f"Unsupported engine: {self.engine}")

    def _transcribe_offline(self, wav_bytes: bytes) -> str:
        try:
            import whisper
        except ImportError as exc:
            raise TranscriptionError("Missing dependency: install openai-whisper") from exc

        model_name = self.model or "small"
        try:
            model = whisper.load_model(model_name, device="cpu")
        except Exception as exc:
            raise TranscriptionError(
                f"Failed to load offline model '{model_name}'. Ensure the model is available or check network access."
            ) from exc

        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as temp_file:
            temp_file.write(wav_bytes)
            temp_name = temp_file.name

        try:
            result = model.transcribe(temp_name)
            return result.get("text", "").strip()
        except Exception as exc:
            raise TranscriptionError("Offline transcription failed.") from exc
        finally:
            try:
                os.unlink(temp_name)
            except OSError:
                pass

    def _transcribe_api(self, wav_bytes: bytes) -> str:
        url = os.environ.get("OPENAI_API_BASE") or "https://api.openai.com/v1"
        key = os.environ.get("OPENAI_API_KEY")
        if not key:
            raise TranscriptionError("Missing OPENAI_API_KEY environment variable for API engine.")

        try:
            import openai
        except ImportError as exc:
            raise TranscriptionError("Missing dependency: install openai") from exc

        openai.api_key = key
        openai.api_base = url

        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as temp_file:
            temp_file.write(wav_bytes)
            temp_name = temp_file.name

        try:
            with open(temp_name, "rb") as audio_file:
                response = openai.Audio.transcribe(
                    model="whisper-1",
                    file=audio_file,
                )
            return response.get("text", "").strip()
        except Exception as exc:
            raise TranscriptionError("API transcription failed.") from exc
        finally:
            try:
                os.unlink(temp_name)
            except OSError:
                pass
