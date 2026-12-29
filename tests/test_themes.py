"""The three GUI themes: every theme is complete, readable (WCAG contrast) and matches the window's first paint."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from autt.gui.app import BACKGROUNDS
from autt.settings import THEMES

WEB = Path(__file__).resolve().parent.parent / "src" / "autt" / "gui" / "web"
TEXT = ("text", "muted", "partial", "danger", "ok")
SURFACES = ("bg", "surface", "surface-2")


def load_themes() -> dict[str, dict[str, str]]:
    css = (WEB / "themes.css").read_text(encoding="utf-8")
    blocks = re.findall(r':root\[data-theme="([\w-]+)"\]\s*\{(.*?)\}', css, re.S)
    return {name: dict(re.findall(r"--([\w-]+):\s*([^;]+);", body)) for name, body in blocks}


THEME_TOKENS = load_themes()


def luminance(hex_colour: str) -> float:
    channels = [int(hex_colour.lstrip("#")[i : i + 2], 16) / 255 for i in (0, 2, 4)]
    linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast(a: str, b: str) -> float:
    high, low = sorted((luminance(a), luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def test_the_css_the_settings_and_the_window_agree_on_the_themes():
    assert set(THEME_TOKENS) == set(THEMES) == set(BACKGROUNDS)
    token_sets = {name: set(tokens) for name, tokens in THEME_TOKENS.items()}
    assert len({frozenset(tokens) for tokens in token_sets.values()}) == 1, token_sets
    for name, tokens in THEME_TOKENS.items():
        # The native window is painted in this colour before the page loads, so a mismatch would flash.
        assert tokens["bg"].upper() == BACKGROUNDS[name].upper(), name


@pytest.mark.parametrize("theme", sorted(THEME_TOKENS))
def test_every_theme_is_readable(theme):
    tokens = THEME_TOKENS[theme]
    too_low = []
    for fg, bg, minimum in (
        [(text, surface, 4.5) for text in TEXT for surface in SURFACES]
        + [("on-accent", "accent", 4.5), ("toast-text", "toast-bg", 4.5)]
        + [("mic", "surface", 4.5), ("speaker", "surface", 4.5)]  # the headings in the Input list
        + [("go-glyph", "go", 3.0), ("stop-glyph", "stop", 3.0), ("focus", "bg", 3.0)]
    ):
        ratio = contrast(tokens[fg], tokens[bg])
        if ratio < minimum:
            too_low.append(f"--{fg} on --{bg}: {ratio:.2f} < {minimum}")
    assert not too_low, too_low


@pytest.mark.parametrize(("theme", "previous_go", "previous_stop"), [
    ("light", "#16834A", "#C8281C"),
    ("dark", "#1FA35B", "#E5372A"),
])
def test_light_and_dark_record_controls_are_brighter(theme, previous_go, previous_stop):
    tokens = THEME_TOKENS[theme]
    assert luminance(tokens["go"]) >= luminance(previous_go) * 1.25
    assert luminance(tokens["stop"]) >= luminance(previous_stop) * 1.25
