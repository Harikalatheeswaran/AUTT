"""Speech models: what exists, whether it is on disk, and how to download it safely.

Models are never part of the git repository. They live in ``paths.models_dir()``; a packaged build can also ship
some in its own ``models`` folder, which is looked at first. A download goes
into ``<folder>.partial`` (so an interrupted one resumes), is checked, and only then renamed to
``<folder>``. That rename is what makes ``is_downloaded`` trustworthy.
"""
from __future__ import annotations

import os
import shutil
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from urllib.parse import urlparse

from . import offline, paths

Progress = Callable[[float, str], None]
# downloader(repo_id=..., local_dir=..., allow_patterns=..., on_bytes=...) fetches files into local_dir
Downloader = Callable[..., None]


class ModelError(Exception):
    """A model id is unknown or a model operation cannot proceed."""


class ModelDownloadError(ModelError):
    """A download failed. The message says what to do next."""


@dataclass(frozen=True)
class ModelSpec:
    id: str
    engine: str
    label: str
    repo_id: str
    allow_patterns: tuple[str, ...]
    required_files: tuple[str, ...]
    total_bytes: int
    license: str
    # A model that is not on the Hub is one checksummed file at a URL (``required_files[0]``).
    url: str | None = None
    sha256: str | None = None

    @property
    def folder(self) -> str:
        return self.id

    @property
    def size_mb(self) -> int:
        return round(self.total_bytes / 1e6)

    @property
    def host(self) -> str:
        """Where the download comes from, for the confirmation message."""
        return urlparse(self.url).hostname or "" if self.url else "huggingface.co"


_FASTER_WHISPER_PATTERNS = ("config.json", "preprocessor_config.json", "model.bin", "tokenizer.json", "vocabulary.*")
_FASTER_WHISPER_REQUIRED = ("config.json", "model.bin", "tokenizer.json")
_OPENAI_WHISPER_HOST = "https://openaipublic.azureedge.net/main/whisper/models/"

_CATALOG = (
    ModelSpec(
        id="parakeet-v3-int8",
        engine="parakeet",
        label="Parakeet V3 (int8)",
        repo_id="istupakov/parakeet-tdt-0.6b-v3-onnx",
        allow_patterns=("config.json", "vocab.txt", "nemo128.onnx",
                        "encoder-model.int8.onnx", "decoder_joint-model.int8.onnx"),
        required_files=("config.json", "vocab.txt", "nemo128.onnx",
                        "encoder-model.int8.onnx", "decoder_joint-model.int8.onnx"),
        total_bytes=670_619_803,
        license="CC-BY-4.0",
    ),
    ModelSpec(
        id="faster-whisper-small",
        engine="faster-whisper",
        label="faster-whisper small",
        repo_id="Systran/faster-whisper-small",
        allow_patterns=_FASTER_WHISPER_PATTERNS,
        required_files=_FASTER_WHISPER_REQUIRED,
        total_bytes=486_212_372,
        license="MIT",
    ),
    ModelSpec(
        id="faster-whisper-base",
        engine="faster-whisper",
        label="faster-whisper base (smaller, less accurate)",
        repo_id="Systran/faster-whisper-base",
        allow_patterns=_FASTER_WHISPER_PATTERNS,
        required_files=_FASTER_WHISPER_REQUIRED,
        total_bytes=147_882_941,
        license="MIT",
    ),
    ModelSpec(
        id="openai-whisper-small",
        engine="openai-whisper",
        label="openai-whisper small",
        repo_id="",
        allow_patterns=(),
        required_files=("small.pt",),
        total_bytes=483_617_219,
        license="MIT",
        url=_OPENAI_WHISPER_HOST + "9ecf779972d90ba49c06d968637d720dd632c55bbf19d441fb42bf17a411e794/small.pt",
        sha256="9ecf779972d90ba49c06d968637d720dd632c55bbf19d441fb42bf17a411e794",
    ),
    ModelSpec(
        id="openai-whisper-base",
        engine="openai-whisper",
        label="openai-whisper base (smaller, less accurate)",
        repo_id="",
        allow_patterns=(),
        required_files=("base.pt",),
        total_bytes=145_262_807,
        license="MIT",
        url=_OPENAI_WHISPER_HOST + "ed3a0b6b1c0edf879ad9b11b1af5a0e6ab5db9205f891f668f8b0e6c6326e34e/base.pt",
        sha256="ed3a0b6b1c0edf879ad9b11b1af5a0e6ab5db9205f891f668f8b0e6c6326e34e",
    ),
)
_DEFAULT_MODEL = {
    "parakeet": "parakeet-v3-int8",
    "faster-whisper": "faster-whisper-small",
    "openai-whisper": "openai-whisper-small",
}
_DISK_HEADROOM = 1.15


def catalog() -> list[ModelSpec]:
    return list(_CATALOG)


def get_spec(model_id: str) -> ModelSpec:
    for spec in _CATALOG:
        if spec.id == model_id:
            return spec
    known = ", ".join(spec.id for spec in _CATALOG)
    raise ModelError(f"Unknown model '{model_id}'. Available: {known}.")


def default_model_for(engine: str) -> ModelSpec | None:
    model_id = _DEFAULT_MODEL.get(engine)
    return get_spec(model_id) if model_id else None


def spec_for(engine: str, model_id: str | None = None) -> ModelSpec:
    """The model an engine should use: the one asked for if it belongs to that engine, else its default."""
    if model_id is None:
        spec = default_model_for(engine)
        if spec is None:
            raise ModelError(f"The {engine} engine does not use a downloadable model.")
        return spec
    spec = get_spec(model_id)
    if spec.engine != engine:
        mine = ", ".join(s.id for s in _CATALOG if s.engine == engine)
        raise ModelError(f"'{model_id}' is a {spec.engine} model and cannot be used by {engine}. Use one of: {mine}.")
    return spec


def _file_ok(path: Path) -> bool:
    try:
        return path.is_file() and path.stat().st_size > 0
    except OSError:
        return False


def _complete(folder: Path, spec: ModelSpec) -> bool:
    return all(_file_ok(folder / name) for name in spec.required_files)


def _downloaded_path(spec: ModelSpec) -> Path:
    return paths.models_dir() / spec.folder


def model_path(spec: ModelSpec) -> Path:
    """Where the model is: the copy shipped inside a packaged build if there is one, else the models folder."""
    bundled = paths.bundled_models_dir()
    if bundled is not None and _complete(bundled / spec.folder, spec):
        return bundled / spec.folder
    return _downloaded_path(spec)


def is_downloaded(spec: ModelSpec) -> bool:
    """True when the model can be used right now, whether it was downloaded or shipped with the app."""
    return _complete(model_path(spec), spec)


def size_on_disk(spec: ModelSpec) -> int:
    folder = model_path(spec)
    if not folder.is_dir():
        return 0
    return sum(item.stat().st_size for item in folder.rglob("*") if item.is_file())


def remove(spec: ModelSpec) -> bool:
    """Delete a downloaded model (and any half-finished download). True if the model was there.

    A model shipped inside a packaged build is never touched.
    """
    folder = _downloaded_path(spec)
    existed = folder.exists()
    shutil.rmtree(folder, ignore_errors=True)
    shutil.rmtree(folder.with_name(spec.folder + ".partial"), ignore_errors=True)
    return existed


def _free_bytes(path: Path) -> int:
    return shutil.disk_usage(path).free


def _hf_download(*, repo_id: str, local_dir: Path, allow_patterns: tuple[str, ...], on_bytes: Callable[[int], None]) -> None:
    from huggingface_hub import snapshot_download
    from huggingface_hub.utils import tqdm as hf_tqdm

    class ByteCounter(hf_tqdm):
        # The Hub library reports file progress through tqdm bars; count the byte bars, print nothing.
        def __init__(self, *args, **kwargs):
            kwargs["disable"] = True
            self._counts_bytes = kwargs.get("unit") == "B"
            initial = kwargs.get("initial") or 0
            super().__init__(*args, **kwargs)
            if self._counts_bytes and initial:
                on_bytes(int(initial))

        def update(self, n=1):
            if self._counts_bytes and n:
                on_bytes(int(n))
            return super().update(n)

    snapshot_download(repo_id, local_dir=local_dir, allow_patterns=list(allow_patterns), tqdm_class=ByteCounter)


def _url_download(*, url: str, local_dir: Path, filename: str, sha256: str, on_bytes: Callable[[int], None]) -> None:
    import hashlib
    import urllib.request

    part = local_dir / (filename + ".part")
    digest = hashlib.sha256()
    with urllib.request.urlopen(url, timeout=30) as source, open(part, "wb") as out:
        while chunk := source.read(1 << 20):
            out.write(chunk)
            digest.update(chunk)
            on_bytes(len(chunk))
    if digest.hexdigest() != sha256:
        part.unlink(missing_ok=True)
        raise ValueError("the checksum does not match, so the file is damaged or was changed")
    os.replace(part, local_dir / filename)


def download(
    spec: ModelSpec,
    progress: Progress | None = None,
    *,
    downloader: Downloader | None = None,
    free_bytes: Callable[[Path], int] | None = None,
) -> Path:
    """Download a model into the models folder. The only network use is inside ``allow_network``."""
    report = progress or (lambda fraction, text: None)
    fetch = downloader or _hf_download
    free = free_bytes or _free_bytes

    root = paths.models_dir()
    root.mkdir(parents=True, exist_ok=True)
    needed = int(spec.total_bytes * _DISK_HEADROOM)
    available = free(root)
    if available < needed:
        raise ModelDownloadError(
            f"Not enough free disk space for {spec.label}: it needs about {needed // 10**6} MB "
            f"but only {available // 10**6} MB is free on {root.anchor or root}."
        )

    final = root / spec.folder
    partial = root / (spec.folder + ".partial")
    partial.mkdir(exist_ok=True)

    lock = threading.Lock()
    done = 0

    def on_bytes(count: int) -> None:
        nonlocal done
        with lock:
            done += count
            fraction = min(done / spec.total_bytes, 0.99)
            report(fraction, f"Downloading {spec.label}: {done / 1e6:.0f} of {spec.total_bytes / 1e6:.0f} MB")

    report(0.0, f"Starting download of {spec.label}")
    try:
        with offline.allow_network(f"download {spec.id}"):
            if spec.url:
                (downloader or _url_download)(
                    url=spec.url, local_dir=partial, filename=spec.required_files[0], sha256=spec.sha256, on_bytes=on_bytes
                )
            else:
                fetch(repo_id=spec.repo_id, local_dir=partial, allow_patterns=spec.allow_patterns, on_bytes=on_bytes)
    except Exception as exc:
        retry = "Run the same command again to retry." if spec.url else "Run the same command again to continue where it stopped."
        raise ModelDownloadError(f"Could not download {spec.label}: {exc}. {retry}") from exc

    missing = [name for name in spec.required_files if not _file_ok(partial / name)]
    if missing:
        raise ModelDownloadError(
            f"The download of {spec.label} finished but these files are missing: {', '.join(missing)}. "
            "Run the same command again."
        )

    shutil.rmtree(partial / ".cache", ignore_errors=True)
    try:
        if final.exists():
            shutil.rmtree(final)
        os.replace(partial, final)
    except OSError as exc:
        raise ModelDownloadError(
            f"Downloaded {spec.label} but could not move it into place ({exc}). "
            "Close any program using the models folder and run the command again."
        ) from exc
    report(1.0, f"{spec.label} is ready")
    return final
