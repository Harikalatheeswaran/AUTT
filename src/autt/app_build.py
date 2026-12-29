"""Turn AUTT into a standalone Windows app that runs without Python or uv.

    uv run --group build python scripts\\build.py [--model ID ...] [--with-openai-whisper] [--icon FILE]

(or ``uv run autt --rebuild [same options]``, which deletes the previous build first)
makes ``Builds\\AUTT\\`` with two programs that share one folder of libraries:

* ``AUTT.exe``: the window (no console).
* ``autt-cli.exe``: the terminal interface, ``setup`` and ``doctor``.

The build runs in three steps, and each step is printed as it happens:

1. Download the chosen models that are not on this PC yet. It asks first unless ``--yes`` is given.
2. PyInstaller (``scripts\\autt.spec``) copies Python, AUTT and every library AUTT imports into ``Builds\\AUTT``.
3. Copy the chosen models to ``Builds\\AUTT\\models``. The packaged app looks there before its usual models
   folder. Then ``build-info.json`` is written, recording what is inside.

The window's "Build app" dialog runs this same command (``uv_command``) and shows its output line by line.
"""
from __future__ import annotations

import argparse
import datetime
import importlib.metadata
import importlib.util
import json
import os
import platform
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import models, offline, paths

OUT_DIR_NAME = "Builds"
APP_FOLDER = "AUTT"
WORK_FOLDER = ".work"
INFO_FILE = "build-info.json"
ICON_TYPES = (".ico", ".png", ".jpg", ".jpeg")
WHISPER_EXTRA = "whisper-legacy"
# Size of Builds\AUTT without models, in MB. Measured on Windows 11 x64 with Python 3.14. The estimate uses this
# number until the first build records the real size in build-info.json.
BASE_MB = 304
DISK_HEADROOM = 1.2  # PyInstaller's work folder and the copy step need some room on top of the app itself


@dataclass(frozen=True)
class BuildOptions:
    models: tuple[str, ...] = ()
    openai_whisper: bool = False
    icon: Path | None = None
    out_dir: Path | None = None  # default: <AUTT folder>\Builds


@dataclass(frozen=True)
class Estimate:
    app_mb: int  # Python, AUTT and the default libraries
    torch_mb: int  # openai-whisper and torch, when included
    models_mb: int
    download_mb: int  # what has to come from the internet first

    @property
    def total_mb(self) -> int:
        return self.app_mb + self.torch_mb + self.models_mb


def torch_mb() -> int:
    from .engines import registry

    return next((info.size_mb or 0) for info in registry.available_engines() if info.name == "openai-whisper")


def whisper_installed() -> bool:
    return all(importlib.util.find_spec(module) is not None for module in ("whisper", "torch"))


def tools_installed() -> bool:
    return importlib.util.find_spec("PyInstaller") is not None


def find_uv() -> str | None:
    """The uv program. ``uv run`` tells its children where it is in the UV variable."""
    named = os.environ.get("UV")
    if named and Path(named).is_file():
        return named
    return shutil.which("uv")


def out_dir(options: BuildOptions) -> Path | None:
    if options.out_dir is not None:
        return options.out_dir
    root = paths.project_root()
    return root / OUT_DIR_NAME if root is not None else None


def app_dir(options: BuildOptions) -> Path | None:
    folder = out_dir(options)
    return folder / APP_FOLDER if folder is not None else None


def problem(options: BuildOptions, *, system: str = sys.platform) -> str | None:
    """Why this build cannot run, in words, or None when it can."""
    if system != "win32":
        return ("Building the AUTT app works on Windows only for now. "
                "Run this build on Windows; Linux app support is not available yet.")
    if paths.is_frozen() or paths.project_root() is None:
        return "Build AUTT from its source folder (the one with pyproject.toml), not from an installed or packaged AUTT."
    known = {spec.id: spec for spec in models.catalog()}
    for model_id in options.models:
        spec = known.get(model_id)
        if spec is None:
            return f"Unknown model: {model_id}. Choose from: {', '.join(known)}."
        if spec.engine == "openai-whisper" and not options.openai_whisper:
            return f"{model_id} needs the openai-whisper libraries (torch), so include them too (--with-openai-whisper)."
    if options.icon is not None:
        if options.icon.suffix.lower() not in ICON_TYPES:
            return "The icon must be a .ico, .png, .jpg or .jpeg file."
        if not options.icon.is_file():
            return f"Icon not found: {options.icon}"
    return None


def last_build(options: BuildOptions) -> dict | None:
    folder = app_dir(options)
    try:
        info = json.loads((folder / INFO_FILE).read_text(encoding="utf-8")) if folder is not None else None
    except (OSError, ValueError):
        return None
    return info if isinstance(info, dict) else None


def base_mb(options: BuildOptions) -> int:
    """The app without models or torch: from the last build if there was one, else the measured BASE_MB."""
    info = last_build(options) or {}
    try:
        size = int(info["app_bytes"]) / 1e6 - (torch_mb() if info.get("openai_whisper") else 0)
    except (KeyError, TypeError, ValueError):
        return BASE_MB
    return round(size) if size > 0 else BASE_MB


def estimate(options: BuildOptions) -> Estimate:
    specs = [models.get_spec(model_id) for model_id in options.models]
    torch = torch_mb() if options.openai_whisper else 0
    download = sum(spec.size_mb for spec in specs if not models.is_downloaded(spec))
    if options.openai_whisper and not whisper_installed():
        download += torch
    return Estimate(base_mb(options), torch, sum(spec.size_mb for spec in specs), download)


def free_mb(folder: Path) -> int:
    probe = folder
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent
    return shutil.disk_usage(probe).free // 10**6


def disk_problem(options: BuildOptions) -> str | None:
    folder = out_dir(options)
    if folder is None:
        return "The build output folder is not available."
    needed = round(estimate(options).total_mb * DISK_HEADROOM)
    free = free_mb(folder)
    if free < needed:
        return f"Not enough free disk space: the build needs about {needed} MB but only {free} MB is free."
    return None


def folder_bytes(folder: Path) -> int:
    if not folder.is_dir():
        return 0
    return sum(item.stat().st_size for item in folder.rglob("*") if item.is_file())


def is_build(folder: Path) -> bool:
    """True for a folder an AUTT build made (even one that stopped halfway), or an empty one."""
    return not any(folder.iterdir()) or any((folder / name).exists() for name in ("AUTT.exe", "_internal", INFO_FILE))


def delete_previous(options: BuildOptions) -> None:
    """Delete the last build and PyInstaller's work folder. Raises OSError, with the build intact, if it is in use."""
    app, work = app_dir(options), out_dir(options) / WORK_FOLDER
    if app.is_dir():
        doomed = app.with_name(f".{APP_FOLDER}-deleting")
        shutil.rmtree(doomed, ignore_errors=True)  # left over if an earlier delete was interrupted
        app.rename(doomed)  # Windows refuses this while a file inside is in use, so it is all or nothing
        shutil.rmtree(doomed)
    shutil.rmtree(work, ignore_errors=True)


def uv_command(options: BuildOptions, uv: str = "uv") -> list[str]:
    """Start without syncing; the script prepares dependencies without reinstalling the running app."""
    root = paths.project_root()
    script = root / "scripts" / "build.py" if root is not None else Path("scripts", "build.py")
    command = [uv, "run", "--no-sync", "python", str(script), "--prepare", "--yes"]
    for model_id in options.models:
        command += ["--model", model_id]
    if options.openai_whisper:
        command.append("--with-openai-whisper")
    if options.icon is not None:
        command += ["--icon", str(options.icon)]
    if options.out_dir is not None:
        command += ["--out", str(options.out_dir)]
    return command


def _version() -> str:
    try:
        return importlib.metadata.version("autt")
    except importlib.metadata.PackageNotFoundError:
        return "dev"


def _print_now(text: str) -> None:
    print(text, flush=True)


def _progress(out: Callable[[str], None]) -> Callable[[float, str], None]:
    last = [-1]

    def report(fraction: float, text: str) -> None:
        step = int(fraction * 10)
        if step != last[0] or fraction >= 1.0:
            last[0] = step
            out(f"  {int(fraction * 100):>3}%  {text}")

    return report


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="scripts\\build.py",
        description="Build the standalone AUTT app for Windows: Builds\\AUTT\\AUTT.exe (window) and autt-cli.exe (terminal).",
    )
    parser.add_argument(
        "--model", action="append", default=[], metavar="ID", choices=[spec.id for spec in models.catalog()],
        help="Put this model inside the app, so it works offline from the first start. Repeat for more. "
             "Without it the app downloads a model the first time one is needed.",
    )
    parser.add_argument("--with-openai-whisper", action="store_true",
                        help="Include the openai-whisper engine and torch (about 627 MB more).")
    parser.add_argument("--icon", type=Path, help="Picture for the app icon: .ico, .png, .jpg or .jpeg.")
    parser.add_argument("--out", type=Path, help="Folder to build into (default: Builds in the AUTT folder).")
    parser.add_argument("--yes", "-y", action="store_true", help="Do not ask before downloading models.")
    parser.add_argument("--rebuild", action="store_true",
                        help="Delete the previous build first, if there is one, then build a new one.")
    parser.add_argument("--prepare", action="store_true",
                        help="Install build dependencies with uv without reinstalling the running AUTT app.")
    return parser


def main(
    argv: list[str] | None = None,
    *,
    out: Callable[[str], None] = _print_now,
    ask: Callable[[str], str] = input,
    run: Callable[..., subprocess.CompletedProcess] = subprocess.run,
    download: Callable[..., object] = models.download,
    clock: Callable[[], float] = time.monotonic,
) -> int:
    args = _parser().parse_args(argv)
    # Like the app, the build is offline except while it downloads a model the user asked for.
    offline.enforce()
    options = BuildOptions(
        models=tuple(dict.fromkeys(args.model)),
        openai_whisper=args.with_openai_whisper,
        icon=args.icon.resolve() if args.icon else None,
        out_dir=args.out.resolve() if args.out else None,
    )
    reason = problem(options)
    if reason:
        out(reason)
        return 2
    reason = disk_problem(options)
    if reason:
        out(reason)
        return 1
    previous = app_dir(options)
    if args.rebuild and previous.is_dir() and not is_build(previous):
        out(f"{previous} does not look like an AUTT build, so it was not deleted. Choose another --out folder.")
        return 2
    started = clock()
    root = paths.project_root()
    if args.prepare:
        uv = find_uv()
        if uv is None:
            out("Preparing the build needs uv. Install uv, then run the build again.")
            return 2
        command = [uv, "sync", "--locked", "--group", "build", "--no-install-project", "--inexact"]
        if options.openai_whisper:
            command += ["--extra", WHISPER_EXTRA]
        out("Preparing build dependencies with uv (without reinstalling AUTT)...")
        result = run(command, env=dict(os.environ), cwd=str(root))
        if result.returncode != 0:
            out(f"Build dependencies could not be prepared (uv exit code {result.returncode}).")
            return 1
        importlib.invalidate_caches()
    if not tools_installed():
        out("PyInstaller is not installed here. Start the build with: uv run --group build python scripts\\build.py")
        return 2
    if options.openai_whisper and not whisper_installed():
        out("The openai-whisper libraries (torch) are not installed. Build with this command, which installs them first:")
        out("  " + subprocess.list2cmdline(uv_command(options)))
        return 2

    target, app = out_dir(options), app_dir(options)
    specs = [models.get_spec(model_id) for model_id in options.models]
    sizes = estimate(options)
    out(f"Building AUTT into {app}")
    out(f"  Python, AUTT and its libraries: about {sizes.app_mb} MB")
    if sizes.torch_mb:
        out(f"  openai-whisper and torch: about {sizes.torch_mb} MB")
    for spec in specs:
        out(f"  {spec.label} model: {spec.size_mb} MB")
    out(f"  Total: about {sizes.total_mb} MB")
    reason = disk_problem(options)
    if reason:
        out(reason)
        return 1

    missing = [spec for spec in specs if not models.is_downloaded(spec)]
    if not missing:
        out("Step 1 of 3: no models to download.")
    else:
        out(f"Step 1 of 3: these models are not on this PC yet. They are downloaded once "
            f"({sum(spec.size_mb for spec in missing)} MB):")
        for spec in missing:
            out(f"  {spec.label}: {spec.size_mb} MB from {spec.host}")
        if not args.yes:
            try:
                answer = ask("Download them now? [y/N] ").strip().lower()
            except EOFError:
                answer = ""
            if answer not in ("y", "yes"):
                out("Nothing was built.")
                return 1
        for spec in missing:
            try:
                download(spec, _progress(out))
            except models.ModelDownloadError as exc:
                out(str(exc))
                return 1

    if args.rebuild:  # only now, so a build that cannot start never costs you the old one
        if app.is_dir():
            out(f"Deleting the previous build in {app}...")
        try:
            delete_previous(options)
        except OSError as exc:
            out(f"The previous build could not be deleted ({exc.strerror or exc}). Close AUTT.exe and autt-cli.exe from {app}, "
                "then try again.")
            return 1

    out("Step 2 of 3: packing Python, AUTT and its libraries with PyInstaller. This takes a minute or two...")
    env = dict(os.environ)
    env["AUTT_BUILD_OPTIONS"] = json.dumps({
        "icon": str(options.icon) if options.icon else None,
        "openai_whisper": options.openai_whisper,
    })
    result = run(
        [sys.executable, "-m", "PyInstaller", str(root / "scripts" / "autt.spec"), "--noconfirm",
         "--distpath", str(target), "--workpath", str(target / WORK_FOLDER), "--log-level", "ERROR"],
        env=env, cwd=str(root),
    )
    if result.returncode != 0:
        out(f"PyInstaller stopped with exit code {result.returncode}. Its messages are above.")
        out(f"If a message says access is denied, close AUTT.exe and autt-cli.exe from {app}, then build again.")
        return 1

    bundle = app / "models"
    if not specs:
        out("Step 3 of 3: no models to copy. The app downloads one the first time it is needed.")
    for spec in specs:
        out(f"Step 3 of 3: copying the {spec.label} model into the app ({spec.size_mb} MB)...")
        shutil.copytree(models.model_path(spec), bundle / spec.folder, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns(".cache", "*.part"))

    models_bytes = folder_bytes(bundle)
    app_bytes = folder_bytes(app) - models_bytes
    info = {
        "version": _version(),
        "built": datetime.datetime.now().isoformat(timespec="seconds"),
        "python": platform.python_version(),
        "app_bytes": app_bytes,
        "models": [spec.id for spec in specs],
        "models_bytes": models_bytes,
        "openai_whisper": options.openai_whisper,
        "icon": options.icon.name if options.icon else None,
    }
    (app / INFO_FILE).write_text(json.dumps(info, indent=2) + "\n", encoding="utf-8")
    out(f"Done in {clock() - started:.0f} s. The app folder is {(app_bytes + models_bytes) / 1e6:.0f} MB.")
    out(f"  Window:   {app / 'AUTT.exe'}")
    out(f"  Terminal: {app / 'autt-cli.exe'}")
    out("To share it, zip the whole AUTT folder. It runs on Windows 10 and 11 without Python "
        "(the window also needs the Microsoft Edge WebView2 Runtime, which Windows 11 has).")
    return 0
