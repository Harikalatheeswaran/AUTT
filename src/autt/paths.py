"""Where AUTT keeps things on disk.

Nothing here creates folders: callers that write a file create its parent first.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from platformdirs import user_data_dir

APP_NAME = "AUTT"


def is_frozen() -> bool:
    """True inside a packaged build (AUTT.exe or autt-cli.exe made by scripts\\build.py)."""
    return bool(getattr(sys, "frozen", False))


def bundled_models_dir() -> Path | None:
    """Models shipped with a packaged build (``<app folder>\\models``, read-only). None when run from source."""
    return Path(sys.executable).resolve().parent / "models" if is_frozen() else None


def cli_command() -> str:
    """How the user starts AUTT in a terminal, for messages such as "run `<this> setup`"."""
    return "autt-cli.exe" if is_frozen() else "uv run autt"


def data_dir() -> Path:
    """Per-user app data: %LOCALAPPDATA%\\AUTT on Windows (override: AUTT_DATA_DIR)."""
    override = os.environ.get("AUTT_DATA_DIR")
    if override:
        return Path(override)
    return Path(user_data_dir(APP_NAME, appauthor=False))


def models_dir() -> Path:
    """Downloaded speech models live here, never inside the git repository."""
    override = os.environ.get("AUTT_MODELS_DIR")
    return Path(override) if override else data_dir() / "models"


def settings_path() -> Path:
    return data_dir() / "settings.json"


def logs_dir() -> Path:
    return data_dir() / "logs"


def project_root(start: Path | None = None) -> Path | None:
    """The source checkout this code runs from, or None when installed as a package.

    A checkout is the folder that holds both pyproject.toml and src\\autt, two levels above this file.
    """
    module = Path(start) if start is not None else Path(__file__)
    candidate = module.resolve().parent.parent.parent
    if (candidate / "pyproject.toml").is_file() and (candidate / "src" / "autt").is_dir():
        return candidate
    return None


def audio_dir() -> Path:
    """Where saved recordings go.

    AUTT_AUDIO_DIR, else the checkout's git-ignored Audio folder, else <data dir>\\Audio.
    """
    override = os.environ.get("AUTT_AUDIO_DIR")
    if override:
        return Path(override)
    root = project_root()
    return (root / "Audio") if root is not None else data_dir() / "Audio"


def describe_location(path: Path) -> dict[str, str]:
    """A short UI label, never a path to open. External overrides show only their final component."""
    target = path.resolve()
    roots = [(data_dir(), "User app data"), (project_root(), "Project folder")]
    if is_frozen():
        roots.append((Path(sys.executable).resolve().parent, "App folder"))
    for root, location in roots:
        if root is None:
            continue
        try:
            relative = target.relative_to(root.resolve())
        except ValueError:
            continue
        label = f"{APP_NAME}/{relative.as_posix()}" if relative.parts else APP_NAME
        return {"label": label, "location": location}
    return {"label": f"{APP_NAME}/{target.name}", "location": "Custom location"}
