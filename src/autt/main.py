from __future__ import annotations

import argparse
import datetime
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from .audio import AudioDeviceOption, AudioError, list_audio_devices, record_audio
from .banners import get_random_banner
from .ffmpeg_support import ensure_ffmpeg_on_path
from .keyboard import KeyboardStopError, create_stop_listener
from .streaming import stream_transcribe
from .transcriber import Transcriber, TranscriptionError
from .vad import VADError, trim_silence
from .ui import (
    audio_source_menu_panel,
    banner_panel,
    console,
    error_panel,
    live_transcript_panel,
    render_instructions,
    status_panel,
    transcript_panel,
    transcription_progress,
)


DEFAULT_STOP_KEY = "esc"
DEFAULT_MAX_SECONDS = 360
DEFAULT_ENGINE = "offline"


def format_save_filename(timestamp: datetime.datetime) -> str:
    return timestamp.strftime("transcript-%Y%m%d-%H%M%S.txt")


def format_audio_filename(timestamp: datetime.datetime, extension: str = "mp3") -> str:
    return timestamp.strftime(f"AUTT_Audio_%Y%m%d-%H%M%S.{extension}")


def stage_temp_audio(audio_folder: Path, wav_bytes: bytes, timestamp: datetime.datetime) -> Path:
    """Temporarily persist the just-captured audio to the Audio/ folder.

    This file is a safety-net copy of the recording (in case a crash happens
    during transcription) and is deleted automatically unless the user later
    chooses to save the recording explicitly.
    """
    audio_folder.mkdir(parents=True, exist_ok=True)
    temp_path = audio_folder / f"{format_audio_filename(timestamp, 'wav')}.tmp"
    temp_path.write_bytes(wav_bytes)
    return temp_path


def prompt_yes_no(prompt: str) -> bool:
    response = console.input(f"{prompt} ").strip().lower()
    return response in {"y", "yes"}


def ffmpeg_available() -> bool:
    return ensure_ffmpeg_on_path() is not None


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


def prompt_for_audio_device(devices: list[AudioDeviceOption]) -> AudioDeviceOption:
    """Show a numbered menu of detected audio sources and return the chosen one."""
    console.print(audio_source_menu_panel(devices))

    while True:
        choice = console.input("Enter option number: ").strip()
        if choice.isdigit():
            selected = int(choice)
            if 1 <= selected <= len(devices):
                return devices[selected - 1]
        console.print("Invalid selection, please try again.", style="bold red")


def run_streaming(
    stop_event: threading.Event,
    args: argparse.Namespace,
    transcriber: Transcriber,
    device_option: AudioDeviceOption | None,
) -> tuple[bytes, str]:
    """Drive stream_transcribe inside a live-updating Rich panel.

    stream_transcribe calls the callbacks from this same thread, so updating
    the Live display from them is single-threaded and safe.
    """
    from rich.live import Live

    state = {"text": "", "status": "Listening..."}
    with Live(live_transcript_panel("", state["status"]), console=console, refresh_per_second=8) as live:
        def on_update(text: str) -> None:
            state["text"] = text
            live.update(live_transcript_panel(text, state["status"]))

        def on_status(message: str) -> None:
            state["status"] = message
            live.update(live_transcript_panel(state["text"], message))

        wav_bytes, transcript_text, _duration = stream_transcribe(
            stop_event,
            args.max_seconds,
            transcriber,
            source=args.source or "microphone",
            device_option=device_option,
            on_update=on_update,
            on_status=on_status,
        )
    return wav_bytes, transcript_text


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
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
    parser.add_argument(
        "--source",
        choices=["microphone", "system"],
        default=None,
        help=(
            "Audio source: 'microphone' or 'system' (records system audio output, Windows only). "
            "If omitted, you'll be prompted interactively to pick a detected device."
        ),
    )
    parser.add_argument(
        "--no-vad",
        action="store_true",
        help="Disable voice-activity detection (keep silent stretches instead of trimming them).",
    )
    parser.add_argument(
        "--stream",
        action="store_true",
        help="Live mode: transcribe each utterance as you pause, instead of once at the end.",
    )
    arguments = sys.argv[1:] if argv is None else argv
    if arguments and arguments[0] == "--":
        arguments = arguments[1:]
    return parser.parse_args(arguments)


def main() -> int:
    args = parse_args()
    console.clear()
    console.print(banner_panel(get_random_banner()))

    device_option: AudioDeviceOption | None = None
    if args.source is None:
        try:
            devices = list_audio_devices()
        except AudioError as exc:
            console.print(error_panel(str(exc)))
            return 1
        device_option = prompt_for_audio_device(devices)
        source_label = device_option.display
    else:
        source_label = args.source

    instructions = render_instructions(
        args.stop_key, args.max_seconds, args.engine, args.model, source_label
    )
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

    transcriber = Transcriber(engine=args.engine, model=args.model)
    transcript_text: str | None = None

    if args.stream:
        try:
            wav_bytes, transcript_text = run_streaming(stop_event, args, transcriber, device_option)
        except (AudioError, VADError) as exc:
            console.print(error_panel(str(exc)))
            return 1
        finally:
            listener.stop()
        stop_message = "Recording finished."
    else:
        try:
            wav_bytes, duration = record_audio(
                stop_event,
                args.max_seconds,
                source=args.source or "microphone",
                device_option=device_option,
            )
            stopped_by_max = duration >= args.max_seconds
        except AudioError as exc:
            console.print(error_panel(str(exc)))
            return 1
        finally:
            listener.stop()

        stop_message = "Maximum time reached." if stopped_by_max else "Stopped by user."
        console.print(status_panel(False, stop_message))

        if not args.no_vad:
            try:
                wav_bytes = trim_silence(wav_bytes)
            except VADError as exc:
                console.print(
                    f"Voice-activity detection unavailable ({exc}); using full recording.",
                    style="dim",
                )

    audio_folder = Path("Audio")
    recording_timestamp = datetime.datetime.now()
    temp_audio_path = stage_temp_audio(audio_folder, wav_bytes, recording_timestamp)
    console.print(
        f"Audio temporarily stored at {temp_audio_path} (auto-deleted unless you choose to save it).",
        style="dim",
    )

    try:
        if transcript_text is None:
            try:
                with transcription_progress() as progress:
                    task = progress.add_task("Transcribing audio now...", total=None)
                    transcript_text = transcriber.transcribe(wav_bytes)
                    progress.update(task, completed=True)
            except TranscriptionError as exc:
                console.print(error_panel(str(exc)))
                return 1

        console.print(status_panel(False, stop_message))
        console.print()
        console.print()
        console.print()
        console.print(transcript_panel(transcript_text))

        if prompt_yes_no("Save transcript? (y/n)"):
            filename = format_save_filename(datetime.datetime.now())
            path = Path(filename)
            path.write_text(transcript_text, encoding="utf-8")
            console.print(f"Saved transcript to {path}", style="bold green")
        else:
            console.print("Transcript not saved.", style="bold yellow")

        if prompt_yes_no("Save audio recording? (y/n)"):
            audio_filename = format_audio_filename(recording_timestamp, "mp3")
            audio_path = audio_folder / audio_filename
            saved_path = save_audio_file(wav_bytes, audio_path)
            console.print(f"Saved audio to {saved_path}", style="bold green")
            if saved_path.suffix == ".wav":
                console.print(
                    "ffmpeg is not available, so audio was saved as WAV instead of MP3.",
                    style="yellow",
                )
        else:
            console.print("Audio recording discarded (temporary file removed).", style="bold yellow")

        return 0
    finally:
        if temp_audio_path.exists():
            try:
                temp_audio_path.unlink()
            except OSError:
                pass
