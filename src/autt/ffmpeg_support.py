from __future__ import annotations

import os
import platform
import shutil
import stat
import tempfile
from pathlib import Path
from typing import Optional


def ensure_ffmpeg_on_path() -> Optional[str]:
    """Make sure an `ffmpeg` executable is resolvable on PATH.

    If ffmpeg is already installed system-wide, this is a no-op. Otherwise,
    if the `imageio-ffmpeg` package (a regular pip/uv dependency) is
    available, its bundled static binary is copied once into a cache
    directory under a plain "ffmpeg"/"ffmpeg.exe" name, and that directory is
    prepended to PATH for this process. Subprocesses spawned afterwards
    (e.g. whisper's internal ffmpeg calls, or our own mp3 export) then
    resolve "ffmpeg" successfully without requiring a separate system install.

    Returns the resolved ffmpeg executable path, or None if unavailable.
    """
    existing = shutil.which("ffmpeg")
    if existing:
        return existing

    try:
        import imageio_ffmpeg
    except ImportError:
        return None

    try:
        bundled_exe = Path(imageio_ffmpeg.get_ffmpeg_exe())
    except Exception:
        return None

    cache_dir = Path(tempfile.gettempdir()) / "autt-ffmpeg-bin"
    target_name = "ffmpeg.exe" if platform.system() == "Windows" else "ffmpeg"
    target_path = cache_dir / target_name

    if not target_path.exists():
        try:
            cache_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(bundled_exe, target_path)
            if platform.system() != "Windows":
                mode = target_path.stat().st_mode
                target_path.chmod(mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)
        except OSError:
            return None

    os.environ["PATH"] = str(cache_dir) + os.pathsep + os.environ.get("PATH", "")
    return str(target_path)
