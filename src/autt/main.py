from __future__ import annotations

import argparse
import datetime
import os
import queue
import sys
import threading
from pathlib import Path

from rich.live import Live
from rich.panel import Panel
from rich.text import Text

from . import doctor, offline, paths
from .audio import AudioDeviceOption, AudioError, list_audio_devices
from .engines.base import EngineUnavailable
from .engines import registry
from .keyboard import KeyboardStopError, create_stop_listener
from .session import Event, TranscriptionSession
from .sources import SoundcardSource
from .ui import audio_source_menu_panel, console, message_box
from .vad_onnx import VadUnavailable

DEFAULT_MAX_SECONDS = 360
DEFAULT_STOP_KEY = "esc"
ENGINE_CHOICES = (
    "parakeet",
    "faster-whisper",
    "openai-whisper",
    "openai-api",
    "offline",
    "api",
)


def format_save_filename(timestamp: datetime.datetime) -> str:
    return timestamp.strftime("transcript-%Y%m%d-%H%M%S.txt")


def _positive_seconds(value: str) -> int:
    try:
        seconds = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be a positive number of seconds") from exc
    if seconds <= 0:
        raise argparse.ArgumentTypeError("must be a positive number of seconds")
    return seconds


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="AUTT: offline-first audio transcription.")
    parser.add_argument("--cli", action="store_true", help="Run the Rich terminal interface instead of the GUI.")
    parser.add_argument("--rebuild", action="store_true",
                        help="Delete the previous standalone app in Builds and build a new one, then exit. "
                             "Takes the build options; see them with --rebuild --help.")
    parser.add_argument(
        "--engine",
        type=registry.resolve_name,
        choices=ENGINE_CHOICES[:4] + ("offline", "api"),
        default=registry.DEFAULT_ENGINE,
        help="Engine: parakeet (default), faster-whisper, openai-whisper, or openai-api; offline/api are aliases.",
    )
    parser.add_argument("--model", help="Downloaded model id; defaults to the selected engine's recommended model.")
    parser.add_argument("--language", default="auto", help="Language hint such as en, ta or hi (default: auto).")
    parser.add_argument("--source", choices=("microphone", "system"), help="Choose the device type without prompting.")
    parser.add_argument("--device", help="Device number from the list, or the device id.")
    parser.add_argument("--list-devices", action="store_true", help="List audio devices and exit (requires --cli).")
    parser.add_argument("--stop-key", default=DEFAULT_STOP_KEY, help="Global key that stops recording (default: esc).")
    parser.add_argument(
        "--max-seconds",
        type=_positive_seconds,
        default=DEFAULT_MAX_SECONDS,
        help=f"Stop after this many seconds (default: {DEFAULT_MAX_SECONDS}).",
    )
    arguments = sys.argv[1:] if argv is None else argv
    if "--" in arguments:
        arguments = arguments[: arguments.index("--")] + arguments[arguments.index("--") + 1 :]
    return parser.parse_args(arguments)


def _select_device(args: argparse.Namespace) -> AudioDeviceOption:
    devices = list_audio_devices()
    if args.source:
        devices = [device for device in devices if device.kind == args.source]
    if not devices:
        wanted = args.source or "audio"
        raise AudioError(f"No {wanted} devices were detected.")

    if args.device:
        if args.device.isdigit():
            index = int(args.device)
            if 1 <= index <= len(devices):
                return devices[index - 1]
        else:
            for device in devices:
                if device.device_id == args.device:
                    return device
        raise AudioError(f"Device {args.device!r} is not in the available device list.")

    if args.source:
        return next((device for device in devices if device.label.endswith("(default)")), devices[0])

    console.print(audio_source_menu_panel(devices))
    try:
        choice = console.input("Enter option number: ").strip()
    except EOFError as exc:
        raise AudioError("Choose an audio device with --device, or run the CLI in an interactive terminal.") from exc
    if choice.isdigit() and 1 <= int(choice) <= len(devices):
        return devices[int(choice) - 1]
    raise AudioError("Invalid audio device selection.")


def _list_devices() -> int:
    try:
        devices = list_audio_devices()
    except AudioError as exc:
        console.print(f"[bold red]Audio devices unavailable:[/] {exc}")
        return 1
    console.print(audio_source_menu_panel(devices))
    return 0


def _live_panel(final_text: str, partial_text: str, status: str) -> Panel:
    body = Text()
    body.append(f"{status}\n\n", style="bold green")
    body.append(final_text)
    if partial_text:
        if final_text:
            body.append(" ")
        body.append(partial_text, style="dim")
    if not final_text and not partial_text:
        body.append("Waiting for speech...", style="italic grey50")
    return Panel(body, title="Live transcription", border_style="cyan")


def run_cli(args: argparse.Namespace) -> int:
    if args.list_devices:
        return _list_devices()

    engine = None
    listener = None
    listener_started = False
    session = None
    session_started = False
    try:
        device = _select_device(args)
        if args.engine == "openai-api":
            console.print(
                "[bold yellow]Online engine:[/] your audio will be sent to OpenAI for transcription."
            )
            if console.input("Type SEND to confirm, or anything else to cancel: ").strip().casefold() != "send":
                console.print("Online transcription cancelled.")
                return 1

        engine = registry.get_engine(args.engine, model_id=args.model)
        if args.engine == "openai-api":
            engine.confirm_online()
        with console.status(f"Loading {args.engine}..."):
            engine.load()

        console.print(f"Mode: {'ONLINE' if args.engine == 'openai-api' else 'OFFLINE'}")
        console.print(f"Audio source: {device.display}")
        console.print(f"Press Enter to start; press {args.stop_key} to stop.")
        console.input()

        events: queue.Queue[Event] = queue.Queue()
        stopped = threading.Event()

        def on_event(event: Event) -> None:
            events.put(event)
            if event.kind == "stopped":
                stopped.set()

        session = TranscriptionSession(
            SoundcardSource(device),
            engine,
            None if args.language.casefold() == "auto" else args.language,
            on_event,
            max_seconds=args.max_seconds,
        )
        stop_requested = threading.Event()
        listener = create_stop_listener(args.stop_key, stop_requested)
        session.start()
        session_started = True
        listener.start()
        listener_started = True

        final_text = ""
        partial_text = ""
        status = "Listening..."
        errors: list[str] = []
        with Live(_live_panel(final_text, partial_text, status), console=console, refresh_per_second=10) as live:
            while not stopped.is_set() and not stop_requested.wait(0.05):
                while True:
                    try:
                        event = events.get_nowait()
                    except queue.Empty:
                        break
                    if event.kind == "partial":
                        partial_text = event.text
                    elif event.kind == "final":
                        if event.text:
                            final_text = f"{final_text} {event.text}".strip()
                        partial_text = ""
                    elif event.kind == "error":
                        errors.append(event.text)
                    elif event.kind == "status":
                        status = event.text
                    live.update(_live_panel(final_text, partial_text, status))

            transcript = session.stop()
            session_started = False
            while True:
                try:
                    event = events.get_nowait()
                except queue.Empty:
                    break
                if event.kind == "error":
                    errors.append(event.text)
            live.update(_live_panel(transcript, "", "Stopped"))

        for error in errors:
            console.print(f"[bold red]Error:[/] {error}")
        console.print(Panel(transcript or "[dim]No speech was detected.[/]", title="Transcript"))
        return 1 if errors else 0
    except (AudioError, EngineUnavailable, KeyboardStopError, VadUnavailable) as exc:
        console.print(f"[bold red]AUTT:[/] {exc}")
        return 1
    except KeyboardInterrupt:
        if session is not None and session_started:
            session.stop()
            session_started = False
        console.print("\nRecording interrupted.")
        return 130
    finally:
        if session is not None and session_started:
            session.stop()
        if listener is not None and listener_started:
            listener.stop()
        if engine is not None:
            engine.close()


def _run_gui() -> int:
    from .gui.app import run

    return run()


def _is_cli_exe() -> bool:
    """autt-cli.exe, the terminal program of a packaged build, starts the terminal interface by default."""
    return paths.is_frozen() and Path(sys.executable).stem.lower() == "autt-cli"


def main(argv: list[str] | None = None) -> int:
    # AUTT.exe is built without a console, so Python starts with nowhere to print. Give it a sink, so a stray
    # print cannot crash the window.
    windowed = sys.stdout is None
    if windowed:
        sys.stdout = sys.stderr = open(os.devnull, "w", encoding="utf-8")
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="backslashreplace")
    # Offline by default: only an action the user approved (a model download, the online engine) may connect.
    offline.enforce()
    arguments = sys.argv[1:] if argv is None else argv
    if windowed and (arguments[:1] in (["setup"], ["doctor"]) or "--cli" in arguments or "--rebuild" in arguments):
        message_box("AUTT.exe only opens the window. For the terminal interface, setup and doctor, "
                    "run autt-cli.exe from the same folder in a terminal.")
        return 2
    if arguments and arguments[0] == "setup":
        from . import setup_cmd

        return setup_cmd.run(arguments[1:])
    if arguments and arguments[0] == "doctor":
        return doctor.run(arguments[1:])
    if "--rebuild" in arguments:
        from . import app_build

        return app_build.main(["--rebuild", "--prepare", *(a for a in arguments if a not in ("--rebuild", "--"))])
    args = parse_args(arguments)
    if _is_cli_exe():
        args.cli = True
    return run_cli(args) if args.cli else _run_gui()


if __name__ == "__main__":
    raise SystemExit(main())
