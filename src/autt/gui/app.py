"""Opens the AUTT window: pywebview draws ``web/index.html`` with Microsoft Edge WebView2, Python does the rest."""
from __future__ import annotations

import os
from pathlib import Path

from rich.markup import escape

from .. import doctor, offline, paths
from ..settings import DEFAULT_THEME, Settings
from ..ui import console, message_box

WEB_DIR = Path(__file__).resolve().parent / "web"
# The window's own colour before the page has painted, so opening it never flashes white in a dark theme.
# tests/test_themes.py checks these against --bg in web/themes.css.
BACKGROUNDS = {"light": "#F4F6F8", "dark": "#000000", "joker": "#0D0A12"}
WEBVIEW2_INSTALL = "winget install --id Microsoft.EdgeWebView2Runtime -e"


def _fail(text: str) -> int:
    console.print(f"[bold red]AUTT:[/] {escape(text)}", highlight=False)
    if paths.is_frozen():
        message_box(text)  # AUTT.exe has no terminal to print to
    return 1


def run() -> int:
    offline.enforce()
    terminal = "autt-cli.exe" if paths.is_frozen() else "uv run autt --cli"
    try:
        import webview
    except ImportError:
        return _fail(f"pywebview is not installed. Run uv sync, or use the terminal interface: {terminal}")
    if doctor._webview2_version() is None:
        return _fail(
            "The window needs the Microsoft Edge WebView2 Runtime, which is missing on this PC.\n"
            f"Install it with: {WEBVIEW2_INSTALL}\nor use the terminal interface: {terminal}"
        )

    from .api import Api

    settings = Settings.load()
    api = Api(settings)
    window = webview.create_window(
        "AUTT",
        url=str(WEB_DIR / "index.html"),
        js_api=api,
        width=1080,
        height=720,
        min_size=(560, 600),
        background_color=BACKGROUNDS.get(settings.theme, BACKGROUNDS[DEFAULT_THEME]),
        text_select=True,  # pywebview blocks text selection by default; the transcript must be selectable
    )
    api._attach(window)
    api._preload()  # the model loads while the window opens, so it is ready before the first Play
    try:
        webview.start(gui="edgechromium", private_mode=True, debug=bool(os.environ.get("AUTT_GUI_DEBUG")))
    finally:
        api._shutdown()
    return 0
