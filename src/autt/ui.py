from __future__ import annotations

from typing import TYPE_CHECKING, Optional, Sequence
from rich import box
from rich.align import Align
from rich.console import Console
from rich.panel import Panel
from rich.progress import BarColumn, Progress, SpinnerColumn, TextColumn, TimeElapsedColumn
from rich.text import Text

if TYPE_CHECKING:
    from .audio import AudioDeviceOption

console = Console()


def message_box(text: str, title: str = "AUTT") -> None:
    """A Windows error box: AUTT.exe has no terminal, so this is the only way it can explain a problem."""
    import sys

    if sys.platform == "win32":
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, text, title, 0x10)  # 0x10 = MB_ICONERROR

def banner_panel(banner_text: str) -> Panel:
    """Wrap a random ASCII-art banner (see banners.py) in an eye-catching panel.

    Panel itself has no option to center its *body* content (only its
    title/subtitle, via title_align/subtitle_align) - centering the
    renderable inside is what rich.align.Align is for, so we wrap the
    banner text in one explicitly before handing it to Panel.
    """
    body = Align(Text(banner_text, style="bold magenta"), align="center", vertical="middle")
    return Panel(
        body,
        title="[bold cyan]AUTT[/] — Audio To Text",
        subtitle="Interactive transcription CLI",
        border_style="bold magenta",
        box=box.DOUBLE,
        padding=(1, 2),
    )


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


def live_transcript_panel(text: str, status: str = "Listening...") -> Panel:
    """Panel used by the streaming path: growing transcript plus a status line."""
    body = Text()
    body.append(f"{status}\n\n", style="bold green")
    body.append(text or "[italic grey50]Waiting for speech...[/]")
    return Panel(
        body,
        title="Live Transcription",
        subtitle="[dim]transcribes each utterance as you pause[/]",
        border_style="bold cyan",
        box=box.HEAVY,
        padding=(1, 2),
    )


def audio_source_menu_panel(devices: Sequence["AudioDeviceOption"]) -> Panel:
    """Render the numbered audio source picker as a panel instead of plain lines."""
    body = Text()
    for position, option in enumerate(devices, start=1):
        body.append(f"  {position}. ", style="bold yellow")
        body.append(f"{option.display}\n")
    return Panel(
        body,
        title="Select an audio source",
        border_style="bold cyan",
        box=box.HEAVY,
        padding=(1, 2),
    )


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
