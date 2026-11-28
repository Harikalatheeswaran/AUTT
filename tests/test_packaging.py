from __future__ import annotations

import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PYPROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))


def _names(requirements: list[str]) -> set[str]:
    out = set()
    for req in requirements:
        name = req
        for sep in ("[", ">", "<", "=", "~", "!", ";", " "):
            name = name.split(sep)[0]
        out.add(name.lower().replace("_", "-"))
    return out


def test_core_install_is_torch_free():
    core = _names(PYPROJECT["project"]["dependencies"])
    # Anything that pulls torch (or the ffmpeg binary we no longer need) must not be a core dependency.
    assert not core & {"openai-whisper", "silero-vad", "torch", "torchaudio", "imageio-ffmpeg"}


def test_core_has_what_the_default_app_needs():
    core = _names(PYPROJECT["project"]["dependencies"])
    assert {"onnx-asr", "onnxruntime", "faster-whisper", "pywebview", "soundcard", "numpy", "rich", "pynput"} <= core


def test_whisper_legacy_is_an_optional_extra():
    extras = PYPROJECT["project"]["optional-dependencies"]
    assert _names(extras["whisper-legacy"]) == {"openai-whisper"}
    assert "pytest" in _names(extras["test"])


def test_subpackages_and_web_assets_are_packaged():
    setuptools = PYPROJECT["tool"]["setuptools"]
    assert setuptools["packages"]["find"]["include"] == ["autt*"]
    assert "gui/web/*" in setuptools["package-data"]["autt"]


def test_console_script_points_at_main():
    assert PYPROJECT["project"]["scripts"]["autt"] == "autt.main:main"
