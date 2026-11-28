"""User settings, stored as JSON next to the models. A damaged file never stops the app."""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any

from . import paths

THEMES = ("light", "dark", "joker")
DEFAULT_THEME = "dark"


@dataclass
class Settings:
    engine: str = "parakeet"
    model: str | None = None  # None = the engine's default model
    language: str = "auto"
    theme: str = DEFAULT_THEME
    device: str | None = None  # saved input device id
    optional_extras: list[str] = field(default_factory=list)  # e.g. ["whisper-legacy"]

    @classmethod
    def load(cls, path: Path | None = None) -> "Settings":
        target = Path(path) if path is not None else paths.settings_path()
        try:
            raw = json.loads(target.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls()
        if not isinstance(raw, dict):
            return cls()
        if raw.get("theme") == "super-dark":
            raw["theme"] = "dark"

        defaults = cls()
        values: dict[str, Any] = {}
        for item in fields(cls):
            if item.name in raw and _valid(item.name, raw[item.name]):
                values[item.name] = raw[item.name]
            else:
                values[item.name] = getattr(defaults, item.name)
        return cls(**values)

    def save(self, path: Path | None = None) -> Path:
        target = Path(path) if path is not None else paths.settings_path()
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = target.with_name(target.name + ".tmp")
        temp.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")
        os.replace(temp, target)
        return target


def _valid(name: str, value: Any) -> bool:
    if name == "theme":
        return value in THEMES
    if name in ("engine", "language"):
        return isinstance(value, str) and bool(value)
    if name in ("model", "device"):
        return value is None or isinstance(value, str)
    if name == "optional_extras":
        return isinstance(value, list) and all(isinstance(item, str) for item in value)
    return False
