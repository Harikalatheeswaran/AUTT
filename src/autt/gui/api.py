"""The bridge between the AUTT window (JavaScript) and Python.

Two directions:

* **JavaScript -> Python.** The page calls ``window.pywebview.api.<method>(...)``. pywebview runs the matching
  public method of ``Api`` on a new thread and returns its (JSON-able) result to the page as a Promise.
* **Python -> JavaScript.** One *pump* thread sends events in batches with
  ``window.evaluate_js("autt.receive([...])")``. Everything else (the speech engine's thread, model loading,
  downloads) only drops events into a queue, so a slow or busy window can never delay transcription.

pywebview exposes every public attribute and method of the object it is given, so all state here is private
(leading underscore) on purpose.
"""
from __future__ import annotations

import datetime
import importlib.metadata
import json
import logging
import math
import os
import platform
import queue
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Callable

import numpy as np

from .. import app_build, languages, models, offline, paths, recordings
from ..audio import AudioDeviceOption, AudioError, list_audio_devices
from ..engines import registry
from ..engines.base import EngineUnavailable
from ..session import Event, TranscriptionSession
from ..settings import THEMES, Settings
from ..sources import SoundcardSource
from ..sources.base import SAMPLE_RATE
from ..vad_onnx import VadUnavailable
from . import clipboard

log = logging.getLogger(__name__)

GUI_MAX_SECONDS = 3600
LEVEL_INTERVAL_S = 0.1
MAX_TEXT_CHARS = 5_000_000
ONLINE_ENGINE = "openai-api"
WHISPER_LEGACY_COMMAND = "uv sync --extra whisper-legacy"
SHORT_NAMES = {
    "parakeet": "Parakeet V3",
    "faster-whisper": "faster-whisper",
    "openai-whisper": "openai-whisper",
    "openai-api": "OpenAI API",
}
CREDITS = (
    {"name": "Parakeet TDT 0.6B v3 by NVIDIA", "license": "CC-BY-4.0",
     "source": "huggingface.co/nvidia/parakeet-tdt-0.6b-v3",
     "note": "AUTT uses the int8 ONNX export published at huggingface.co/istupakov/parakeet-tdt-0.6b-v3-onnx."},
    {"name": "Silero VAD (voice detection)", "license": "MIT", "source": "github.com/snakers4/silero-vad",
     "note": "The ONNX file that ships inside faster-whisper."},
    {"name": "Whisper and faster-whisper", "license": "MIT", "source": "github.com/SYSTRAN/faster-whisper",
     "note": "Used only when you pick a Whisper engine."},
    {"name": "onnx-asr and ONNX Runtime", "license": "MIT", "source": "github.com/istupakov/onnx-asr",
     "note": "Runs the Parakeet model on your CPU."},
    {"name": "pywebview", "license": "BSD-3-Clause", "source": "github.com/r0x0r/pywebview",
     "note": "Draws this window with the Microsoft Edge WebView2 runtime."},
)


def _version() -> str:
    try:
        return importlib.metadata.version("autt")
    except importlib.metadata.PackageNotFoundError:
        return "dev"


class _MeteredSource:
    """Passes audio frames through unchanged and remembers how loud the latest one was (for the record ring)."""

    def __init__(self, source) -> None:
        self._source = source
        self.label = getattr(source, "label", "")
        self.rms = 0.0

    def frames(self):
        inner = self._source.frames()
        try:
            for frame in inner:
                self.rms = float(np.sqrt(np.mean(frame * frame))) if len(frame) else 0.0
                yield frame
        finally:
            close = getattr(inner, "close", None)
            if close is not None:
                close()  # lets the real source release the device

    def close(self) -> None:
        self._source.close()

    def level(self) -> float:
        """0 (-60 dBFS or quieter) to 1 (full scale), on a decibel scale like a mixing-desk meter."""
        if self.rms <= 1e-6:
            return 0.0
        return round(min(max((20 * math.log10(self.rms) + 60) / 60, 0.0), 1.0), 3)


def _clean_label(option: AudioDeviceOption) -> str:
    return option.label.removesuffix(" (default)")


def _kill_tree(pid: int) -> None:
    """Stop a process and every process it started (uv, then Python, then PyInstaller)."""
    subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, check=False,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


class Api:
    """Every public method is callable from the page as ``window.pywebview.api.<name>()``."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        settings_path: Path | None = None,
        engine_factory: Callable[..., Any] = registry.get_engine,
        engine_list: Callable[[], list] = registry.available_engines,
        device_list: Callable[[], list[AudioDeviceOption]] = list_audio_devices,
        source_factory: Callable[[AudioDeviceOption], Any] = SoundcardSource,
        session_factory: Callable[..., Any] = TranscriptionSession,
        downloader: Callable[..., Any] = models.download,
        save_wav: Callable[[np.ndarray], Path] = recordings.save_wav,
        copy: Callable[[str], None] = clipboard.copy_text,
        open_path: Callable[[str], None] | None = None,
        env: dict[str, str] | None = None,
        max_seconds: float = GUI_MAX_SECONDS,
        build_popen: Callable[..., Any] = subprocess.Popen,
        kill_tree: Callable[[int], None] | None = None,
    ) -> None:
        self._settings = settings or Settings.load(settings_path)
        self._settings_path = settings_path
        self._engine_factory = engine_factory
        self._engine_list = engine_list
        self._device_list = device_list
        self._source_factory = source_factory
        self._session_factory = session_factory
        self._downloader = downloader
        self._save_wav = save_wav
        self._copy = copy
        self._open_path = open_path or getattr(os, "startfile", None)
        self._env = os.environ if env is None else env
        self._max_seconds = max_seconds
        self._build_popen = build_popen
        self._kill_tree = kill_tree or _kill_tree
        self._build_proc = None
        self._build_cancelled = False

        self._lock = threading.RLock()
        self._window = None
        self._outbox: queue.Queue[dict] = queue.Queue()
        self._page_ready = threading.Event()
        self._closed = threading.Event()
        self._pump_thread: threading.Thread | None = None

        name = registry.resolve_name(self._settings.engine)
        # The online engine is never chosen automatically, not even from a saved setting, and the next save
        # must not write it back either.
        if name == ONLINE_ENGINE or name not in SHORT_NAMES:
            name = registry.DEFAULT_ENGINE
            self._settings.engine, self._settings.model = name, None
        self._engine_name = name
        if self._settings.language != languages.AUTO and languages.check(name, self._settings.language):
            self._settings.language = languages.AUTO
        self._engine = None
        self._engine_state: dict[str, Any] = {"state": "idle", "engine": name, "message": "", "seq": 0}
        self._load_gen = 0
        self._download_id: str | None = None

        self._device_options: list[AudioDeviceOption] = []
        self._session = None
        self._meter: _MeteredSource | None = None
        self._stopping = False
        self._last_audio: np.ndarray | None = None
        self._saved_audio: Path | None = None
        self._last_transcript = ""

    # ---- lifecycle (called from app.py, never from JavaScript) ------------------------------------------------

    def _attach(self, window) -> None:
        self._window = window
        self._pump_thread = threading.Thread(target=self._pump, name="autt-ui-pump", daemon=True)
        self._pump_thread.start()

    def _preload(self) -> None:
        """Start loading the chosen engine in the background, so it is ready before the first Play."""
        self._begin_load()

    def _shutdown(self) -> None:
        self._closed.set()
        with self._lock:
            session, engine = self._session, self._engine
            self._engine = None
            self._load_gen += 1  # a load still running will close its engine instead of keeping it
            build = self._build_proc
            if build is not None:
                self._build_cancelled = True
        if build is not None:
            self._kill_tree(build.pid)  # a build must not carry on invisibly after the window closes
        if session is not None:
            session.stop()
        if engine is not None:
            engine.close()

    # ---- Python -> JavaScript ---------------------------------------------------------------------------------

    def _send(self, payload: dict) -> None:
        self._outbox.put(payload)

    def _pump(self) -> None:
        last_level = 0.0
        while not self._closed.is_set():
            if not self._page_ready.wait(0.1):
                continue
            batch: list[dict] = []
            try:
                batch.append(self._outbox.get(timeout=LEVEL_INTERVAL_S / 2))
                while len(batch) < 200:
                    batch.append(self._outbox.get_nowait())
            except queue.Empty:
                pass
            meter = self._meter
            now = time.monotonic()
            if meter is not None and now - last_level >= LEVEL_INTERVAL_S:
                batch.append({"type": "level", "value": meter.level()})
                last_level = now
            if batch:
                self._deliver(batch)

    def _deliver(self, batch: list[dict]) -> None:
        window = self._window
        if window is None or self._closed.is_set():
            return
        try:
            window.evaluate_js(f"window.autt && window.autt.receive({json.dumps(batch)})")
        except Exception:
            if not self._closed.is_set():
                log.exception("Could not send %d event(s) to the window", len(batch))

    # ---- engine loading ---------------------------------------------------------------------------------------

    def _set_engine_state(self, state: str, message: str = "", **extra: Any) -> None:
        with self._lock:
            seq = self._engine_state["seq"] + 1
            self._engine_state = {"state": state, "engine": self._engine_name, "message": message, "seq": seq, **extra}
            self._send({"type": "engine", **self._engine_state})

    def _info(self, name: str):
        return next((info for info in self._engine_list() if info.name == name), None)

    def _model_spec(self, name: str):
        try:
            return models.spec_for(name, self._settings.model)
        except models.ModelError:
            try:
                return models.spec_for(name)
            except models.ModelError:
                return None  # the online engine has no model to download

    @staticmethod
    def _model_row(spec) -> dict:
        return {
            "id": spec.id,
            "label": spec.label,
            "size_mb": spec.size_mb,
            "host": spec.host,
            "license": spec.license,
            "downloaded": models.is_downloaded(spec),
        }

    def _begin_load(self) -> None:
        with self._lock:
            self._load_gen += 1
            gen, name = self._load_gen, self._engine_name
            old, self._engine = self._engine, None
        if old is not None:
            old.close()  # free the old model's memory before the next one loads
        short = SHORT_NAMES.get(name, name)

        info = self._info(name)
        if info is None or not info.installed:
            command = WHISPER_LEGACY_COMMAND if info is not None and info.install_extra else None
            self._set_engine_state("needs-install", f"{short} is not installed on this PC.", command=command)
            return
        spec = self._model_spec(name)
        if spec is not None and not models.is_downloaded(spec):
            self._set_engine_state(
                "needs-model",
                f"{spec.label} has to be downloaded once ({spec.size_mb} MB). After that it works offline.",
                model=self._model_row(spec),
            )
            return
        self._set_engine_state("loading", f"Loading {short}...")
        threading.Thread(target=self._load, args=(gen, name, spec), name="autt-load", daemon=True).start()

    def _load(self, gen: int, name: str, spec) -> None:
        short = SHORT_NAMES.get(name, name)
        engine = None
        try:
            engine = self._engine_factory(name, model_id=spec.id if spec is not None else None)
            if name == ONLINE_ENGINE:
                engine.confirm_online()  # the user confirmed in the page before this load was started
            engine.load()
        except EngineUnavailable as exc:
            with self._lock:
                if gen == self._load_gen:
                    self._set_engine_state("unavailable", exc.hint)
            return
        except Exception as exc:
            log.exception("Loading %s failed", name)
            with self._lock:
                if gen == self._load_gen:
                    self._set_engine_state("error", f"{short} could not start: {exc}")
            return
        with self._lock:
            current = gen == self._load_gen and not self._closed.is_set()
            if current:
                self._engine = engine
                self._set_engine_state("ready", f"{short} is ready.")
        if not current:
            engine.close()  # the user picked another engine (or closed the window) while this one loaded

    # ---- data for the page ------------------------------------------------------------------------------------

    def _engine_rows(self) -> list[dict]:
        rows = []
        for info in self._engine_list():
            spec = self._model_spec(info.name)
            rows.append({
                "name": info.name,
                "label": info.label,
                "short": SHORT_NAMES.get(info.name, info.name),
                "installed": info.installed,
                "online": info.online,
                "language_hint": info.supports_language_hint,
                "hint": info.hint,
                "size_mb": info.size_mb,
                "install_extra": info.install_extra,
                "model": self._model_row(spec) if spec is not None else None,
            })
        return rows

    def _components(self) -> list[dict]:
        infos = {info.name: info for info in self._engine_list()}
        default_model = models.default_model_for(registry.DEFAULT_ENGINE)
        rows = []
        for spec in models.catalog():
            engine = infos.get(spec.engine)
            ready_to_download = bool(engine and engine.installed)
            rows.append({
                "id": spec.id,
                "name": f"{spec.label} model",
                "kind": "model",
                "required": default_model is not None and spec.id == default_model.id,
                "size_mb": spec.size_mb,
                "internet": f"Once, to download it from {spec.host}",
                "status": "installed" if models.is_downloaded(spec) else "missing",
                "can_download": ready_to_download,
                "note": "" if ready_to_download else f"Install the {SHORT_NAMES[spec.engine]} libraries first.",
            })
        whisper = infos.get("openai-whisper")
        installed = bool(whisper and whisper.installed)
        left_out = not installed and paths.is_frozen()  # a packaged app cannot install libraries into itself
        rows.append({
            "id": "whisper-legacy",
            "name": "openai-whisper libraries (includes torch)",
            "kind": "python-extra",
            "required": False,
            "size_mb": whisper.size_mb if whisper else 627,
            "internet": "Once, to install. It runs offline afterwards.",
            "status": "installed" if installed else "missing",
            "command": None if left_out else WHISPER_LEGACY_COMMAND,
            "note": registry.NOT_IN_BUILD if left_out else "About 627 MB of libraries plus a model.",
        })
        rows.append({
            "id": ONLINE_ENGINE,
            "name": "OpenAI API",
            "kind": "online",
            "required": False,
            "size_mb": None,
            "internet": "Every recording: your audio is sent to OpenAI.",
            "status": "key set" if self._env.get("OPENAI_API_KEY", "").strip() else "no key",
            "note": "Needs the OPENAI_API_KEY environment variable and your confirmation each time you pick it.",
        })
        return rows

    def _about(self) -> dict:
        action = offline.last_online_action()
        bundled = paths.bundled_models_dir()
        return {
            "version": _version(),
            "python": platform.python_version(),
            "cli_command": paths.cli_command(),
            "offline_guard": not offline.network_allowed(),
            "last_online": f"{action.reason} (at {action.started:%H:%M:%S})" if action else None,
            "paths": {
                "models": paths.describe_location(paths.models_dir()),
                "bundled_models": paths.describe_location(bundled) if bundled is not None else None,
                "audio": paths.describe_location(paths.audio_dir()),
                "settings": paths.describe_location(self._settings_path or paths.settings_path()),
            },
            "credits": list(CREDITS),
        }

    def _refresh_devices(self) -> tuple[list[dict], str | None]:
        try:
            options = self._device_list()
        except AudioError as exc:
            with self._lock:
                self._device_options = []
            return [], str(exc)
        with self._lock:
            self._device_options = list(options)
        return [
            {"id": o.device_id, "label": _clean_label(o), "kind": o.kind, "default": o.label.endswith("(default)")}
            for o in options
        ], None

    def _pick_device(self) -> AudioDeviceOption | None:
        with self._lock:
            options, wanted = list(self._device_options), self._settings.device
        for option in options:
            if option.device_id == wanted:
                return option
        microphones = [o for o in options if o.kind == "microphone"]
        defaults = [o for o in microphones if o.label.endswith("(default)")]
        return (defaults or microphones or options or [None])[0]

    def _save_settings(self) -> None:
        try:
            self._settings.save(self._settings_path)
        except OSError:
            log.exception("Could not save the settings")

    # ---- called from JavaScript -------------------------------------------------------------------------------

    def bootstrap(self) -> dict:
        """Everything the page needs to draw itself. Also tells the pump that the page can receive events."""
        devices, device_error = self._refresh_devices()
        chosen = self._pick_device()
        with self._lock:
            snapshot = {
                "version": _version(),
                "theme": self._settings.theme,
                "themes": list(THEMES),
                "engine": self._engine_name,
                "engine_state": dict(self._engine_state),
                "engines": self._engine_rows(),
                "language": self._settings.language,
                "languages": [{"code": l.code, "name": l.name, "engines": list(l.engines)} for l in languages.all_languages()],
                "devices": devices,
                "device": chosen.device_id if chosen else None,
                "device_error": device_error,
                "recording": self._session is not None,
                "components": self._components(),
                "about": self._about(),
            }
        self._page_ready.set()
        return snapshot

    def info(self) -> dict:
        """Fresh data for the Info and About tabs (after a download, for example)."""
        return {"engines": self._engine_rows(), "components": self._components(), "about": self._about()}

    def list_devices(self) -> dict:
        devices, error = self._refresh_devices()
        chosen = self._pick_device()
        return {"devices": devices, "device": chosen.device_id if chosen else None, "error": error}

    def select_device(self, device_id: str) -> dict:
        with self._lock:
            if self._session is not None:
                return {"ok": False, "message": "Stop the recording before you change the input."}
            if not any(o.device_id == device_id for o in self._device_options):
                return {"ok": False, "message": "That device is no longer connected. Press Refresh."}
            self._settings.device = device_id
            self._save_settings()
        return {"ok": True}

    def set_theme(self, name: str) -> dict:
        if name not in THEMES:
            return {"ok": False, "message": f"Unknown theme: {name}"}
        with self._lock:
            self._settings.theme = name
            self._save_settings()
        return {"ok": True}

    def select_engine(self, name: str, confirmed: bool = False) -> dict:
        name = registry.resolve_name(str(name))
        info = self._info(name)
        if info is None:
            return {"ok": False, "message": f"Unknown engine: {name}"}
        with self._lock:
            if self._session is not None:
                return {"ok": False, "message": "Stop the recording before you switch engines."}
        if not info.installed:
            return {
                "ok": False,
                "needs": "install",
                "message": info.hint,
                "command": WHISPER_LEGACY_COMMAND if info.install_extra else None,
                "size_mb": info.size_mb,
            }
        if info.online and confirmed is not True:
            return {"ok": False, "needs": "confirm-online", "message": info.hint}

        note = None
        with self._lock:
            self._engine_name = name
            if not info.online:  # the online engine is never remembered as the default
                if self._settings.engine != name:
                    self._settings.model = None
                self._settings.engine = name
            language = self._settings.language
            if language != languages.AUTO and languages.check(name, language):
                note = f"{SHORT_NAMES[name]} does not cover {languages.language_name(language)}, so the language is back on auto."
                self._settings.language = languages.AUTO
            self._save_settings()
            language = self._settings.language
        self._begin_load()
        return {"ok": True, "engine": name, "language": language, "language_note": note}

    def select_language(self, code: str) -> dict:
        code = str(code)
        if code != languages.AUTO and languages.language_name(code) is None:
            return {"ok": False, "message": f"Unknown language: {code}"}
        with self._lock:
            if self._session is not None:
                return {"ok": False, "message": "Stop the recording before you change the language."}
            problem = languages.check(self._engine_name, code)
            if problem:
                return {"ok": False, "message": problem}
            self._settings.language = code
            self._save_settings()
        return {"ok": True}

    def download_model(self, model_id: str | None = None, confirmed: bool = False) -> dict:
        if confirmed is not True:
            return {"ok": False, "message": "A download needs your confirmation first."}
        try:
            spec = models.get_spec(model_id) if model_id else self._model_spec(self._engine_name)
        except models.ModelError as exc:
            return {"ok": False, "message": str(exc)}
        if spec is None:
            return {"ok": False, "message": "This engine does not use a downloadable model."}
        with self._lock:
            if self._download_id is not None:
                return {"ok": False, "message": "A download is already running. Wait for it to finish."}
            self._download_id = spec.id
        threading.Thread(target=self._run_download, args=(spec,), name="autt-download", daemon=True).start()
        return {"ok": True, "model_id": spec.id}

    def _run_download(self, spec) -> None:
        last = [0.0]

        def progress(fraction: float, text: str) -> None:
            now = time.monotonic()
            if fraction >= 1.0 or now - last[0] >= 0.25:
                last[0] = now
                self._send({"type": "download", "model_id": spec.id, "fraction": round(fraction, 4), "text": text})

        try:
            self._downloader(spec, progress)
        except Exception as exc:
            if not isinstance(exc, models.ModelError):
                log.exception("Download of %s failed", spec.id)
            message = str(exc).replace("Run the same command again", "Press Download again")
            self._send({"type": "download", "model_id": spec.id, "error": message})
            return
        finally:
            with self._lock:
                self._download_id = None
        self._send({"type": "download", "model_id": spec.id, "done": True, "text": f"{spec.label} is downloaded."})
        with self._lock:
            waiting = self._engine_state["state"] == "needs-model" and spec.engine == self._engine_name
        if waiting:
            self._begin_load()

    def start_recording(self) -> dict:
        with self._lock:
            if self._session is not None:
                return {"ok": False, "message": "Already recording."}
            engine = self._engine
            if engine is None or self._engine_state["state"] != "ready":
                return {"ok": False, "message": "The speech model is not ready yet."}
            hint = languages.hint_for(self._settings.language, engine.supports_language_hint)
        if not self._device_options:
            self._refresh_devices()
        device = self._pick_device()
        if device is None:
            return {"ok": False, "message": "No microphone or speaker was found. Connect one and press Refresh."}

        holder: dict[str, Any] = {}
        try:
            meter = _MeteredSource(self._source_factory(device))
            session = self._session_factory(
                meter, engine, hint, lambda event: self._on_session_event(holder.get("session"), event),
                max_seconds=self._max_seconds,
            )
        except (VadUnavailable, AudioError) as exc:
            return {"ok": False, "message": str(exc)}
        holder["session"] = session
        with self._lock:
            if self._session is not None:
                return {"ok": False, "message": "Already recording."}
            self._session, self._meter, self._stopping = session, meter, False
            self._last_audio, self._saved_audio, self._last_transcript = None, None, ""
        try:
            session.start()
        except Exception as exc:
            log.exception("The recording could not start")
            with self._lock:
                self._session, self._meter = None, None
            return {"ok": False, "message": f"The recording could not start: {exc}"}
        return {"ok": True, "device": _clean_label(device), "kind": device.kind, "language": hint}

    def _on_session_event(self, session, event: Event) -> None:
        payload: dict[str, Any] = {"type": "session", "kind": event.kind, "segment": event.segment, "text": event.text}
        if event.kind == "stopped":
            audio = session.recording() if session is not None else np.zeros(0, np.int16)
            with self._lock:
                if self._session is session:
                    self._session, self._meter, self._stopping = None, None, False
                self._last_audio = audio if audio.size else None
                self._saved_audio = None
                self._last_transcript = event.text
            payload["seconds"] = round(audio.size / SAMPLE_RATE, 1)
            payload["has_audio"] = bool(audio.size)
        self._send(payload)

    def stop_recording(self) -> dict:
        with self._lock:
            session = self._session
            if session is None:
                return {"ok": False, "message": "Nothing is recording."}
            if self._stopping:
                return {"ok": True}
            self._stopping = True
        # stop() waits for the last sentence; the page hears about it through the 'stopped' event.
        threading.Thread(target=session.stop, name="autt-stop", daemon=True).start()
        return {"ok": True}

    def save_audio(self) -> dict:
        with self._lock:
            audio, saved = self._last_audio, self._saved_audio
        if saved is not None:
            return {"ok": True, "path": str(saved), "folder": str(saved.parent), "already": True}
        if audio is None:
            return {"ok": False, "message": "There is no recording to save."}
        try:
            path = Path(self._save_wav(audio))
        except (OSError, ValueError) as exc:
            return {"ok": False, "message": f"The recording could not be saved: {exc}"}
        with self._lock:
            if self._last_audio is audio:
                self._saved_audio = path
        return {"ok": True, "path": str(path), "folder": str(path.parent)}

    def save_transcript(self, text: str) -> dict:
        if not isinstance(text, str) or not text.strip():
            return {"ok": False, "message": "There is no transcript to save."}
        if len(text) > MAX_TEXT_CHARS:
            return {"ok": False, "message": "The transcript is too long to save from here."}
        window = self._window
        if window is None:
            return {"ok": False, "message": "The window is not ready."}
        try:
            import webview

            save_dialog = webview.FileDialog.SAVE
        except (ImportError, AttributeError):
            save_dialog = 30  # pywebview's FileDialog.SAVE
        name = datetime.datetime.now().strftime("AUTT_Transcript_%Y%m%d-%H%M%S.txt")
        chosen = window.create_file_dialog(
            save_dialog, directory=str(paths.audio_dir()), save_filename=name, file_types=("Text files (*.txt)",)
        )
        if not chosen:
            return {"ok": False, "cancelled": True}
        target = Path(chosen if isinstance(chosen, str) else chosen[0])
        try:
            target.write_text(text, encoding="utf-8")
        except OSError as exc:
            return {"ok": False, "message": f"The transcript could not be saved: {exc}"}
        return {"ok": True, "path": str(target)}

    def copy_text(self, text: str) -> dict:
        if not isinstance(text, str) or len(text) > MAX_TEXT_CHARS:
            return {"ok": False, "message": "Only a transcript can be copied."}
        try:
            self._copy(text)
        except OSError as exc:
            return {"ok": False, "message": str(exc)}
        return {"ok": True}

    def open_folder(self, kind: str) -> dict:
        folders = {"audio": paths.audio_dir, "models": paths.models_dir, "build": self._build_folder}
        if kind not in folders or self._open_path is None:
            return {"ok": False, "message": "That folder cannot be opened from here."}
        folder = folders[kind]()
        if folder is None:
            return {"ok": False, "message": "There is no build yet."}
        try:
            folder.mkdir(parents=True, exist_ok=True)
            self._open_path(str(folder))
        except OSError as exc:
            return {"ok": False, "message": f"Could not open {folder}: {exc}"}
        return {"ok": True, "path": str(folder)}

    # ---- building the standalone app (only when AUTT runs from its source folder) ------------------------------

    @staticmethod
    def _build_folder() -> Path | None:
        folder = app_build.app_dir(app_build.BuildOptions())
        return folder if folder is not None and folder.is_dir() else None

    @staticmethod
    def _build_problem() -> str | None:
        reason = app_build.problem(app_build.BuildOptions())
        if reason is None and app_build.find_uv() is None:
            reason = "The build needs uv, which was not found. Install uv, then start AUTT with: uv run autt"
        return reason

    def build_info(self) -> dict:
        """What the Build app dialog shows. ``available`` is False in a packaged or installed AUTT."""
        options = app_build.BuildOptions()
        folder = app_build.out_dir(options)
        if folder is None or paths.is_frozen():
            return {"available": False, "reason": app_build.problem(options), "running": False}
        reason = self._build_problem()
        whisper = self._info("openai-whisper")
        with self._lock:
            running = self._build_proc is not None
        default = models.default_model_for(registry.DEFAULT_ENGINE)
        return {
            "available": reason is None,
            "reason": reason,
            "running": running,
            "out_dir": str(folder / app_build.APP_FOLDER),
            "out_label": paths.describe_location(folder / app_build.APP_FOLDER)["label"],
            "has_build": (folder / app_build.APP_FOLDER / "AUTT.exe").is_file(),
            "base_mb": app_build.base_mb(options),
            "free_mb": app_build.free_mb(folder),
            "tools_installed": app_build.tools_installed(),
            "openai_whisper": {"installed": bool(whisper and whisper.installed), "size_mb": app_build.torch_mb()},
            "models": [
                {"id": spec.id, "label": spec.label, "engine": spec.engine, "engine_short": SHORT_NAMES[spec.engine],
                 "size_mb": spec.size_mb, "host": spec.host, "downloaded": models.is_downloaded(spec),
                 "needs_torch": spec.engine == "openai-whisper", "default": default is not None and spec.id == default.id}
                for spec in models.catalog()
            ],
        }

    def pick_icon(self) -> dict:
        window = self._window
        if window is None:
            return {"ok": False, "message": "The window is not ready."}
        try:
            import webview

            open_dialog = webview.FileDialog.OPEN
        except (ImportError, AttributeError):
            open_dialog = 10  # pywebview's FileDialog.OPEN
        chosen = window.create_file_dialog(
            open_dialog, allow_multiple=False, file_types=("Pictures (*.png;*.jpg;*.jpeg;*.ico)",)
        )
        if not chosen:
            return {"ok": False, "cancelled": True}
        icon = Path(chosen if isinstance(chosen, str) else chosen[0])
        reason = app_build.problem(app_build.BuildOptions(icon=icon))
        if reason:
            return {"ok": False, "message": reason}
        return {"ok": True, "path": str(icon), "name": icon.name}

    def start_build(self, options: dict, confirmed: bool = False) -> dict:
        """Run scripts\\build.py through uv in the background; its output arrives as 'build' events."""
        if confirmed is not True:
            return {"ok": False, "message": "A build needs your confirmation first."}
        if not isinstance(options, dict):
            return {"ok": False, "message": "The build options are not valid."}
        icon = options.get("icon")
        chosen = app_build.BuildOptions(
            models=tuple(dict.fromkeys(str(model_id) for model_id in options.get("models") or ())),
            openai_whisper=options.get("openai_whisper") is True,
            icon=Path(str(icon)) if icon else None,
        )
        reason = self._build_problem() or app_build.problem(chosen) or app_build.disk_problem(chosen)
        if reason:
            return {"ok": False, "message": reason}
        root, folder = paths.project_root(), app_build.app_dir(chosen)
        command = app_build.uv_command(chosen, uv=app_build.find_uv() or "uv")
        env = {**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"}
        with self._lock:
            if self._build_proc is not None:
                return {"ok": False, "message": "A build is already running."}
            if self._session is not None:
                return {"ok": False, "message": "Stop the recording first: building keeps the processor busy."}
            try:
                proc = self._build_popen(
                    command, cwd=str(root), env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", bufsize=1,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            except OSError as exc:
                return {"ok": False, "message": f"The build could not start: {exc}"}
            self._build_proc, self._build_cancelled = proc, False
        offline.record("build the AUTT app (installs PyInstaller once and downloads any models it needs)")
        threading.Thread(target=self._read_build, args=(proc, folder), name="autt-build", daemon=True).start()
        return {"ok": True, "command": subprocess.list2cmdline(command), "folder": str(folder)}

    def _read_build(self, proc, folder: Path) -> None:
        try:
            for line in proc.stdout:
                line = line.rstrip()
                if line:
                    self._send({"type": "build", "line": line[:500]})
        finally:
            code = proc.wait()
            with self._lock:
                cancelled = self._build_cancelled
                if self._build_proc is proc:
                    self._build_proc = None
            self._send({"type": "build", "done": True, "ok": code == 0 and not cancelled, "cancelled": cancelled,
                        "code": code, "folder": str(folder)})

    def cancel_build(self) -> dict:
        with self._lock:
            proc = self._build_proc
            if proc is None:
                return {"ok": False, "message": "No build is running."}
            self._build_cancelled = True
        self._kill_tree(proc.pid)
        return {"ok": True}
