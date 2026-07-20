from __future__ import annotations

import contextlib
import os
import tempfile
import warnings
from typing import Iterator, Optional

from .ffmpeg_support import ensure_ffmpeg_on_path

warnings.filterwarnings(
    "ignore",
    message=r".*FP16 is not supported on CPU; using FP32 instead.*",
)


class TranscriptionError(Exception):
    """Raised when transcription cannot complete."""


@contextlib.contextmanager
def _temp_wav_file(wav_bytes: bytes) -> Iterator[str]:
    """Write wav_bytes to a temporary file and yield its path, cleaning up after use."""
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as temp_file:
        temp_file.write(wav_bytes)
        temp_name = temp_file.name
    try:
        yield temp_name
    finally:
        try:
            os.unlink(temp_name)
        except OSError:
            pass


class Transcriber:
    def __init__(self, engine: str = "offline", model: Optional[str] = None):
        self.engine = engine.lower()
        self.model = model
        self._loaded_model = None
        self._loaded_model_name: Optional[str] = None

    def transcribe(self, wav_bytes: bytes) -> str:
        if self.engine == "offline":
            return self._transcribe_offline(wav_bytes)
        if self.engine == "api":
            return self._transcribe_api(wav_bytes)
        raise TranscriptionError(f"Unsupported engine: {self.engine}")

    def _get_offline_model(self):
        model_name = self.model or "small"
        if self._loaded_model is not None and self._loaded_model_name == model_name:
            return self._loaded_model

        try:
            import whisper
        except ImportError as exc:
            raise TranscriptionError("Missing dependency: install openai-whisper") from exc

        try:
            self._loaded_model = whisper.load_model(model_name, device="cpu")
            self._loaded_model_name = model_name
        except Exception as exc:
            raise TranscriptionError(
                f"Failed to load offline model '{model_name}'. Ensure the model is available or check network access."
            ) from exc
        return self._loaded_model

    def _transcribe_offline(self, wav_bytes: bytes) -> str:
        # whisper.transcribe() shells out to the ffmpeg binary internally to
        # decode the audio file, regardless of our own (optional) ffmpeg use
        # for mp3 export. Try to auto-provision it from the bundled
        # imageio-ffmpeg package before failing with an actionable message.
        if ensure_ffmpeg_on_path() is None:
            raise TranscriptionError(
                "Offline transcription requires the 'ffmpeg' command-line tool, which was not "
                "found on your PATH and could not be auto-provisioned. Install it (e.g. 'winget "
                "install ffmpeg' on Windows, 'brew install ffmpeg' on macOS, or 'apt install ffmpeg' "
                "on Linux) and try again, or run with --engine api instead."
            )

        model = self._get_offline_model()

        with _temp_wav_file(wav_bytes) as temp_name:
            try:
                result = model.transcribe(temp_name)
                return result.get("text", "").strip()
            except Exception as exc:
                raise TranscriptionError(f"Offline transcription failed: {exc}") from exc

    def _transcribe_api(self, wav_bytes: bytes) -> str:
        url = os.environ.get("OPENAI_API_BASE") or "https://api.openai.com/v1"
        key = os.environ.get("OPENAI_API_KEY")
        if not key:
            raise TranscriptionError("Missing OPENAI_API_KEY environment variable for API engine.")

        try:
            from openai import OpenAI
        except ImportError as exc:
            raise TranscriptionError("Missing dependency: install openai") from exc

        client = OpenAI(api_key=key, base_url=url)

        with _temp_wav_file(wav_bytes) as temp_name:
            try:
                with open(temp_name, "rb") as audio_file:
                    response = client.audio.transcriptions.create(
                        model="whisper-1",
                        file=audio_file,
                    )
                return response.text.strip()
            except Exception as exc:
                raise TranscriptionError("API transcription failed.") from exc
