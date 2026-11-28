# PyInstaller recipe for AUTT (a "spec" file is Python that PyInstaller runs).
# Don't run it directly: use `uv run --group build python scripts\build.py`, which passes the options below
# through the AUTT_BUILD_OPTIONS environment variable and copies the chosen models next to the app.
import json
import os
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata

options = json.loads(os.environ.get("AUTT_BUILD_OPTIONS") or "{}")
root = Path(SPECPATH).parent  # noqa: F821 - SPECPATH is defined by PyInstaller
with_whisper = bool(options.get("openai_whisper"))

datas = [(str(root / "src" / "autt" / "gui" / "web"), "autt/gui/web")]
# Files these libraries open at runtime, which PyInstaller cannot see by reading imports:
# soundcard's C declarations, onnx-asr's audio preprocessors and faster-whisper's voice-detection model.
for package in ("soundcard", "onnx_asr", "faster_whisper"):
    datas += collect_data_files(package)
# onnx_asr reads its own version from its package metadata as soon as it is imported
# (`version("onnx-asr")` in onnx_asr/__init__.py). Without this the Parakeet engine fails to load.
datas += copy_metadata("onnx-asr")
try:
    datas += copy_metadata("autt")  # the version shown in the About tab
except Exception:  # AUTT is not installed in this environment (only its source is used): the version shows "dev"
    pass

# Engines are imported by name ("autt.engines.parakeet:ParakeetEngine"), so list every module explicitly.
hiddenimports = collect_submodules("autt") + collect_submodules("onnx_asr")
# PIL (Pillow) is only here to turn a .png icon into .ico while building; the app itself never uses it.
excludes = ["tkinter", "pytest", "_pytest", "IPython", "matplotlib", "PyInstaller", "PIL"]
if with_whisper:
    hiddenimports += collect_submodules("whisper")
    datas += collect_data_files("whisper")
else:
    excludes += ["torch", "torchaudio", "whisper", "silero_vad"]

a = Analysis(
    [str(root / "scripts" / "autt_entry.py")],
    pathex=[str(root / "src")],
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=excludes,
)
pyz = PYZ(a.pure)
# Two programs share one folder of libraries: AUTT.exe opens the window without a console,
# autt-cli.exe runs in a terminal (a program built without a console cannot show the Rich interface).
shared = {"exclude_binaries": True, "icon": options.get("icon") or None, "upx": False}
gui = EXE(pyz, a.scripts, [], name="AUTT", console=False, **shared)
cli = EXE(pyz, a.scripts, [], name="autt-cli", console=True, **shared)
COLLECT(gui, cli, a.binaries, a.datas, name="AUTT", upx=False)
