from __future__ import annotations

from typing import Optional
from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.progress import BarColumn, Progress, SpinnerColumn, TextColumn, TimeElapsedColumn
from rich.text import Text

console = Console()


def render_instructions(
    stop_key: str,
    max_seconds: int,
    engine: str,
    model: Optional[str],
    source: str = "microphone",
) -> Panel:
    text = Text()
    text.append("Interactive transcription is ready.\n", style="bold green")
    text.append("\n")
    text.append("Press Enter to start recording.\n")
    text.append(f"Audio source: {source}\n")
    text.append(f"Stop listening with the configured key: {stop_key}\n")
    text.append(f"Maximum listening time: {max_seconds} seconds\n")
    text.append(f"Engine: {engine}\n")
    if model:
        text.append(f"Model: {model}\n")
    else:
        text.append("Model: default\n")

    return Panel(text, title="AUTT Instructions", border_style="blue")


def status_panel(is_listening: bool, message: str) -> Panel:
    emoji = "🎧" if is_listening else "⏹️"
    body = Text()
    body.append(f"{emoji} ", style="bold")
    body.append("Listening" if is_listening else "Stopped", style="bold green" if is_listening else "bold red")
    body.append("\n")
    body.append(message)
    return Panel(body, title="Microphone Status", border_style="green" if is_listening else "red")


def transcript_panel(text: str) -> Panel:
    body = Text(text or "[italic grey50]Waiting for transcription...[/]", justify="left")
    return Panel(
        body,
        title="Transcription",
        border_style="bold cyan",
        box=box.HEAVY,
        padding=(1, 2),
    )


def error_panel(message: str) -> Panel:
    body = Text(message, style="bold red")
    return Panel(body, title="Error", border_style="red")


def transcription_progress() -> Progress:
    """A loading bar shown while transcription is processing.

    Whisper/the OpenAI API don't report fine-grained percentage progress, so
    this pulses continuously (an indeterminate bar) to reassure the user the
    app is actively working rather than stuck, from the moment recording
    stops until the transcript is ready.
    """
    return Progress(
        SpinnerColumn(),
        TextColumn("[bold cyan]{task.description}"),
        BarColumn(),
        TimeElapsedColumn(),
        console=console,
        transient=True,
    )
