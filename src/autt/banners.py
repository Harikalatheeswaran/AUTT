"""ASCII-art banners shown at startup.

A small, self-contained module: a list of pre-drawn "AUTT" banners in
different styles, plus a helper to pick one at random each time the app
starts. Keeping this separate from ui.py keeps the (purely decorative) art
data out of the functional UI-building code.
"""
from __future__ import annotations

import random

BANNERS: list[str] = [
    # Standard block font
    r"""
    _    _   _ _____ _____
   / \  | | | |_   _|_   _|
  / _ \ | | | | | |   | |
 / ___ \| |_| | | |   | |
/_/   \_\\___/  |_|   |_|
""".strip("\n"),
    # Slanted font
    r"""
    ___    __  ______________
   /   |  / / / /_  __/_  __/
  / /| | / / / / / /   / /
 / ___ |/ /_/ / / /   / /
/_/  |_|\____/ /_/   /_/
""".strip("\n"),
    # Compact small-caps font
    r"""
   _   _ _____ _____
  /_\ | | |_   _|_   _|
 / _ \| |_| | | |   | |
/_/ \_\____/  |_|   |_|
""".strip("\n"),
    # Solid block glyphs
    r"""
 █████╗ ██╗   ██╗████████╗████████╗
██╔══██╗██║   ██║╚══██╔══╝╚══██╔══╝
███████║██║   ██║   ██║      ██║
██╔══██║██║   ██║   ██║      ██║
██║  ██║╚██████╔╝   ██║      ██║
╚═╝  ╚═╝ ╚═════╝    ╚═╝      ╚═╝
""".strip("\n"),
    # Bold shadow font
    r"""
   ▄▄▄       █    ██ ▄▄▄█████▓▄▄▄█████▓
  ▒████▄     ██  ▓██▒▓  ██▒ ▓▒▓  ██▒ ▓▒
  ▒██  ▀█▄  ▓██  ▒██░▒ ▓██░ ▒░▒ ▓██░ ▒░
  ░██▄▄▄▄██ ▓▓█  ░██░░ ▓██▓ ░ ░ ▓██▓ ░
   ▓█   ▓██▒▒▒█████▓   ▒██▒ ░   ▒██▒ ░
""".strip("\n"),
]


def get_random_banner() -> str:
    """Return one randomly chosen ASCII banner (a new one most times the app starts)."""
    return random.choice(BANNERS)
