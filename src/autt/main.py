from __future__ import annotations

import argparse
import datetime
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from .audio import AudioError, record_audio
from .keyboard import KeyboardStopError, create_stop_listener
from .transcriber import Transcriber, TranscriptionError
from .ui import (
    console,
    error_panel,
    layout_panels,
    render_instructions,
    status_panel,
    transcript_panel,
)


DEFAULT_STOP_KEY = "esc"
DEFAULT_MAX_SECONDS = 360
DEFAULT_ENGINE = "offline"


def format_save_filename(timestamp: datetime.datetime) -> str:
    return timestamp.strftime("transcript-%Y%m%d-%H%M%S.txt")


def format_audio_filename(timestamp: datetime.datetime, extension: str = "mp3") -> str:
    return timestamp.strftime(f"Autt-%Y%m%d-%H%M%S.{extension}")


def prompt_yes_no(prompt: str) -> bool:
    response = console.input(f"{prompt} ").strip().lower()
    return response in {"y", "yes"}


def ffmpeg_available() -> bool:
    return shutil.which("ffmpeg") is not None


def save_audio_file(wav_bytes: bytes, audio_path: Path) -> Path:
    if ffmpeg_available():
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as temp_file:
            temp_file.write(wav_bytes)
            temp_name = temp_file.name
        try:
            subprocess.run(
                [
                    "ffmpeg",
                    "-y",
                    "-i",
                    temp_name,
                    "-codec:a",
                    "libmp3lame",
                    "-q:a",
                    "4",
                    str(audio_path),
                ],
                check=True,
                capture_output=True,
            )
            return audio_path
        except subprocess.CalledProcessError:
            pass
        finally:
            try:
                Path(temp_name).unlink()
            except OSError:
                pass

    fallback_path = audio_path.with_suffix(".wav")
    fallback_path.write_bytes(wav_bytes)
    return fallback_path


def countdown(seconds: int = 3) -> None:
    for remaining in range(seconds, 0, -1):
        console.print(f"Listening in {remaining}...", style="bold yellow")
        time.sleep(1)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Interactive transcription CLI with Rich UI.")
    parser.add_argument("--stop-key", default=DEFAULT_STOP_KEY, help="Key to stop recording (default: esc)")
    parser.add_argument(
        "--max-seconds",
        type=int,
        default=DEFAULT_MAX_SECONDS,
        help="Maximum recording time in seconds before auto-stop.",
    )
    parser.add_argument(
        "--engine",
        choices=["offline", "api"],
        default=DEFAULT_ENGINE,
        help="Transcription engine to use.",
    )
    parser.add_argument("--model", help="Offline model name for transcription when using offline engine.")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    console.clear()
    instructions = render_instructions(args.stop_key, args.max_seconds, args.engine, args.model)
    console.print(instructions)
    console.print("Press Enter to begin recording.", style="bold green")
    try:
        input()
    except KeyboardInterrupt:
        console.print(error_panel("Recording cancelled before start."))
        return 0

    stop_event = threading.Event()
    try:
        listener = create_stop_listener(args.stop_key, stop_event)
        listener.start()
    except KeyboardStopError as exc:
        console.print(error_panel(str(exc)))
        return 1

    console.print(status_panel(False, "Waiting for countdown to finish."))
    countdown(3)
    start_time = time.monotonic()
    console.print(status_panel(True, f"Listening now. Press {args.stop_key} to stop."))

    try:
        wav_bytes, duration = record_audio(stop_event, args.max_seconds)
        stopped_by_max = duration >= args.max_seconds
    except AudioError as exc:
        console.print(error_panel(str(exc)))
        return 1
    finally:
        listener.stop()

    stop_message = "Maximum time reached." if stopped_by_max else "Stopped by user."
    console.print(status_panel(False, stop_message))
    console.print(transcript_panel("Transcribing audio now..."))

    transcriber = Transcriber(engine=args.engine, model=args.model)
    try:
        transcript_text = transcriber.transcribe(wav_bytes)
    except TranscriptionError as exc:
        console.print(error_panel(str(exc)))
        return 1

    console.print(layout_panels(status_panel(False, stop_message), transcript_panel(transcript_text)))

    if prompt_yes_no("Save transcript? (y/n)"):
        filename = format_save_filename(datetime.datetime.now())
        path = Path(filename)
        path.write_text(transcript_text, encoding="utf-8")
        console.print(f"Saved transcript to {path}", style="bold green")
    else:
        console.print("Transcript not saved.", style="bold yellow")

    if prompt_yes_no("Save audio recording? (y/n)"):
        audio_folder = Path("Audio")
        audio_folder.mkdir(parents=True, exist_ok=True)
        audio_filename = format_audio_filename(datetime.datetime.now(), "mp3")
        audio_path = audio_folder / audio_filename
        saved_path = save_audio_file(wav_bytes, audio_path)
        console.print(f"Saved audio to {saved_path}", style="bold green")
        if saved_path.suffix == ".wav":
            console.print(
                "ffmpeg is not available, so audio was saved as WAV instead of MP3.",
                style="yellow",
            )
    else:
        console.print("Audio recording discarded.", style="bold yellow")

    return 0
