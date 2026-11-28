"""The GUI bridge (autt.gui.api.Api), driven the way the page drives it, with a fake window, source and engine."""
from __future__ import annotations

import inspect
import json
import os
import sys
import threading
import time
from pathlib import Path

import numpy as np
import pytest
from helpers import SAMPLE_RATE

from autt import app_build, models, offline, paths
from autt.audio import AudioDeviceOption
from autt.engines import registry
from autt.gui import clipboard
from autt.gui.api import WHISPER_LEGACY_COMMAND, Api, _MeteredSource
from autt.session import TranscriptionSession
from autt.settings import Settings
from autt.sources import FRAME, FakeSource

MIC = AudioDeviceOption("Test mic (default)", "🎙", "microphone", "mic-1", 1, 16000)
PAGE_METHODS = {
    "bootstrap", "info", "list_devices", "select_device", "set_theme", "select_engine", "select_language",
    "download_model", "start_recording", "stop_recording", "save_audio", "save_transcript", "copy_text",
    "open_folder", "build_info", "pick_icon", "start_build", "cancel_build",
}


def tone(seconds: float) -> np.ndarray:
    t = np.arange(int(seconds * SAMPLE_RATE)) / SAMPLE_RATE
    return (0.3 * np.sin(2 * np.pi * 300 * t)).astype(np.float32)


def silence(seconds: float) -> np.ndarray:
    return np.zeros(int(seconds * SAMPLE_RATE), np.float32)


def wait_for(predicate, timeout: float = 10.0) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(0.01)
    return False


class LoudVAD:
    """Speech = a loud frame, so these tests do not need the voice-detection model."""

    def reset(self) -> None:
        pass

    def feed(self, frame: np.ndarray) -> np.ndarray:
        return np.array([1.0 if float(np.sqrt(np.mean(frame**2))) > 0.05 else 0.0], np.float32)


class StubEngine:
    supports_language_hint = True

    def __init__(self, name: str, gate: threading.Event | None = None) -> None:
        self.name, self.gate = name, gate
        self.closed = self.online_confirmed = False

    def confirm_online(self) -> None:
        self.online_confirmed = True

    def load(self, progress=None) -> None:
        if self.gate is not None:
            assert self.gate.wait(10), "the test never let the load finish"

    def start_session(self) -> None:
        pass

    def transcribe(self, audio: np.ndarray, language: str | None = None) -> str:
        return "hello"

    def close(self) -> None:
        self.closed = True


class EngineFactory:
    def __init__(self) -> None:
        self.made: list[StubEngine] = []
        self.gates: dict[str, threading.Event] = {}

    def __call__(self, name: str, model_id: str | None = None) -> StubEngine:
        engine = StubEngine(name, self.gates.get(name))
        self.made.append(engine)
        return engine


class FakeWindow:
    """Records what the bridge sends to the page and answers the native file dialog."""

    PREFIX = "window.autt && window.autt.receive("

    def __init__(self) -> None:
        self.events: list[dict] = []
        self.dialogs: list[tuple[int, dict]] = []
        self.dialog_result = None
        self._lock = threading.Lock()

    def evaluate_js(self, script: str) -> None:
        assert script.startswith(self.PREFIX) and script.endswith(")")
        batch = json.loads(script[len(self.PREFIX):-1])
        with self._lock:
            self.events.extend(batch)

    def create_file_dialog(self, dialog_type, **options):
        self.dialogs.append((dialog_type, options))
        return self.dialog_result

    def find(self, event_type: str, /, **match) -> list[dict]:
        with self._lock:
            events = list(self.events)
        return [e for e in events if e["type"] == event_type and all(e.get(k) == v for k, v in match.items())]


def have_model(model_id: str) -> None:
    spec = models.get_spec(model_id)
    folder = models.model_path(spec)
    folder.mkdir(parents=True, exist_ok=True)
    for name in spec.required_files:
        (folder / name).write_bytes(b"model")


@pytest.fixture
def build(tmp_path, monkeypatch):
    for variable, folder in (("AUTT_DATA_DIR", "data"), ("AUTT_MODELS_DIR", "models"), ("AUTT_AUDIO_DIR", "audio")):
        monkeypatch.setenv(variable, str(tmp_path / folder))
    made: list[Api] = []

    def make(*, settings=None, missing=(), audio=None, factory=None, **overrides):
        recording = audio if audio is not None else np.concatenate([tone(1.0), silence(1.0)])
        window = FakeWindow()
        api = Api(
            settings or Settings(),
            settings_path=tmp_path / "settings.json",
            engine_factory=factory or EngineFactory(),
            engine_list=lambda: registry.available_engines(lambda module: module not in missing),
            device_list=lambda: [MIC],
            source_factory=lambda device: FakeSource(recording, pace_s=0.001),
            session_factory=lambda *args, **kwargs: TranscriptionSession(*args, vad=LoudVAD(), **kwargs),
            env={},
            **overrides,
        )
        api._attach(window)
        made.append(api)
        return api, window

    yield make
    for api in made:
        api._shutdown()


def test_events_wait_for_the_page_then_arrive_in_order(build):
    have_model("parakeet-v3-int8")
    api, window = build()
    api._preload()
    time.sleep(0.3)
    assert window.events == []  # the page has not asked for anything yet, so nothing is pushed into it

    snapshot = api.bootstrap()

    assert snapshot["engine"] == "parakeet" and snapshot["recording"] is False
    assert wait_for(lambda: window.find("engine", state="ready"))
    states = [e["state"] for e in window.find("engine")]
    assert states == ["loading", "ready"]


def test_record_and_stop_stream_live_text_then_the_whole_transcript(build, tmp_path):
    have_model("parakeet-v3-int8")
    api, window = build(audio=np.concatenate([tone(1.0), silence(120)]))
    api.bootstrap()
    api._preload()
    assert wait_for(lambda: window.find("engine", state="ready"))

    assert api.start_recording() == {"ok": True, "device": "Test mic", "kind": "microphone", "language": None}
    assert wait_for(lambda: window.find("session", kind="final", text="hello"))
    assert api.start_recording()["ok"] is False
    assert api.select_engine("faster-whisper") == {"ok": False, "message": "Stop the recording before you switch engines."}
    assert api.stop_recording() == {"ok": True}
    assert wait_for(lambda: window.find("session", kind="stopped"))

    stopped = window.find("session", kind="stopped")[-1]
    assert stopped["text"] == "hello" and stopped["has_audio"] is True and stopped["seconds"] >= 1.0
    levels = window.find("level")
    assert levels and all(0.0 <= e["value"] <= 1.0 for e in levels)
    assert api.bootstrap()["recording"] is False

    first = api.save_audio()
    assert Path(first["path"]).is_file() and Path(first["path"]).parent == tmp_path / "audio"
    assert api.save_audio() == {**first, "already": True}  # pressing Save audio twice writes one file


def test_a_missing_model_downloads_only_after_confirmation_then_loads(build):
    downloads: list[str] = []

    def downloader(spec, progress):
        progress(0.5, "halfway")
        have_model(spec.id)
        downloads.append(spec.id)
        progress(1.0, "done")

    api, window = build(downloader=downloader)
    api.bootstrap()
    api._preload()
    assert wait_for(lambda: window.find("engine", state="needs-model"))
    gate = window.find("engine", state="needs-model")[-1]
    assert gate["model"]["id"] == "parakeet-v3-int8" and gate["model"]["downloaded"] is False
    assert api.start_recording() == {"ok": False, "message": "The speech model is not ready yet."}

    assert api.download_model()["ok"] is False
    assert downloads == []
    assert api.download_model(confirmed=True) == {"ok": True, "model_id": "parakeet-v3-int8"}

    assert wait_for(lambda: window.find("engine", state="ready"))
    assert downloads == ["parakeet-v3-int8"]
    assert window.find("download", model_id="parakeet-v3-int8", done=True)


def test_the_online_engine_needs_confirmation_and_is_never_remembered(build, tmp_path):
    factory = EngineFactory()
    api, window = build(settings=Settings(engine="openai-api"), factory=factory)
    assert api.bootstrap()["engine"] == "parakeet"  # a saved online choice is never restored

    assert api.select_engine("openai-api")["needs"] == "confirm-online"
    assert factory.made == []
    assert api.select_engine("openai-api", confirmed=True)["ok"] is True
    assert wait_for(lambda: window.find("engine", state="ready", engine="openai-api"))

    assert factory.made[-1].online_confirmed is True
    assert Settings.load(tmp_path / "settings.json").engine == "parakeet"


def test_an_engine_that_is_not_installed_says_how_to_install_it(build):
    api, _ = build(missing={"whisper", "torch"})

    result = api.select_engine("openai-whisper")

    assert result["ok"] is False and result["needs"] == "install"
    assert result["command"] == WHISPER_LEGACY_COMMAND and result["size_mb"] == 627
    assert api.bootstrap()["engine"] == "parakeet"


def test_a_slow_load_that_was_overtaken_is_closed_not_used(build):
    have_model("parakeet-v3-int8")
    have_model("faster-whisper-small")
    factory = EngineFactory()
    factory.gates["parakeet"] = threading.Event()
    api, window = build(factory=factory)
    api.bootstrap()
    api._preload()
    assert wait_for(lambda: factory.made)  # Parakeet is now stuck in load()

    assert api.select_engine("faster-whisper")["ok"] is True
    assert wait_for(lambda: window.find("engine", state="ready", engine="faster-whisper"))
    factory.gates["parakeet"].set()

    slow = factory.made[0]
    assert wait_for(lambda: slow.closed)
    time.sleep(0.2)
    assert [e["engine"] for e in window.find("engine", state="ready")] == ["faster-whisper"]


def test_switching_to_an_engine_without_the_language_puts_it_back_on_auto(build, tmp_path):
    api, _ = build(settings=Settings(engine="faster-whisper", language="ta"))

    result = api.select_engine("parakeet")

    assert result["language"] == "auto" and "Tamil" in result["language_note"]
    assert Settings.load(tmp_path / "settings.json").language == "auto"
    assert api.select_language("ta")["ok"] is False


def test_save_transcript_writes_where_the_user_chose(build, tmp_path):
    api, window = build()
    target = tmp_path / "notes.txt"
    window.dialog_result = (str(target),)

    assert api.save_transcript("hello world") == {"ok": True, "path": str(target)}
    assert target.read_text(encoding="utf-8") == "hello world"
    options = window.dialogs[-1][1]
    assert options["directory"] == str(tmp_path / "audio") and options["save_filename"].endswith(".txt")

    window.dialog_result = None
    assert api.save_transcript("hello")["cancelled"] is True
    assert api.save_transcript("   ")["ok"] is False


@pytest.mark.parametrize("packaged", [False, True])
def test_folder_buttons_follow_current_paths_not_display_labels(build, tmp_path, monkeypatch, packaged):
    root, data = tmp_path / "another checkout", tmp_path / "another user"
    monkeypatch.setattr(paths, "project_root", lambda: None if packaged else root)
    monkeypatch.setattr(sys, "frozen", packaged, raising=False)
    monkeypatch.delenv("AUTT_AUDIO_DIR")
    monkeypatch.delenv("AUTT_MODELS_DIR")
    monkeypatch.setenv("AUTT_DATA_DIR", str(data))
    opened = []
    api, _ = build(open_path=opened.append)
    about = api.info()["about"]
    audio = data / "Audio" if packaged else root / "Audio"
    assert about["cli_command"] == ("autt-cli.exe" if packaged else "uv run autt")
    assert about["paths"]["audio"]["label"] == "AUTT/Audio"
    assert about["paths"]["models"]["label"] == "AUTT/models"
    assert about["paths"]["settings"]["label"] == "AUTT/settings.json"
    assert api.open_folder("audio")["ok"] is True
    assert api.open_folder("models")["ok"] is True
    assert opened == [str(audio), str(data / "models")]
    assert all(Path(folder).is_dir() for folder in opened)

    elsewhere = tmp_path / "external disk" / "recordings"
    monkeypatch.setenv("AUTT_AUDIO_DIR", str(elsewhere))
    assert api.info()["about"]["paths"]["audio"] == {
        "label": "AUTT/recordings", "location": "Custom location",
    }
    assert api.open_folder("audio")["ok"] is True
    assert opened[-1] == str(elsewhere)


def test_the_page_can_reach_only_the_bridge_methods(build):
    # pywebview exposes every public method and walks into every public non-callable attribute.
    api, _ = build()
    public = {name for name in dir(api) if not name.startswith("_")}
    assert public == PAGE_METHODS
    assert all(inspect.ismethod(getattr(api, name)) for name in public)


class FakeBuildProcess:
    """Stands in for the uv build process: prints its lines, then waits for ``release`` if given."""

    pid = 4321

    def __init__(self, lines: list[str], code: int = 0, release: threading.Event | None = None) -> None:
        self.code, self.release = code, release
        self.stdout = self._output(lines)

    def _output(self, lines):
        yield from lines
        if self.release is not None:
            assert self.release.wait(10), "the test never ended the build"

    def wait(self) -> int:
        return self.code


@pytest.fixture
def source_folder(tmp_path, monkeypatch):
    """Pretend AUTT runs from tmp_path, so a build would go to tmp_path\\Builds."""
    monkeypatch.setattr(paths, "project_root", lambda start=None: tmp_path)
    monkeypatch.setattr(app_build, "find_uv", lambda: "uv.exe")
    return tmp_path


def test_the_build_dialog_gets_sizes_and_models_and_builds_only_after_confirmation(build, source_folder):
    have_model("parakeet-v3-int8")
    launched = []

    def popen(command, **kwargs):
        launched.append((command, kwargs))
        return FakeBuildProcess(["Step 1 of 3: no models to download.\n", "\n", "Done in 50 s.\n"])

    api, window = build(build_popen=popen)
    api.bootstrap()

    info = api.build_info()
    assert info["available"] is True and info["running"] is False and info["has_build"] is False
    assert info["out_dir"] == str(source_folder / "Builds" / "AUTT")
    assert info["out_label"] == "AUTT/Builds/AUTT"
    by_id = {m["id"]: m for m in info["models"]}
    assert by_id["parakeet-v3-int8"]["downloaded"] is True and by_id["parakeet-v3-int8"]["default"] is True
    assert by_id["openai-whisper-base"]["needs_torch"] is True and by_id["faster-whisper-small"]["needs_torch"] is False

    assert api.start_build({"models": ["parakeet-v3-int8"]})["ok"] is False
    assert api.start_build({"models": ["openai-whisper-base"]}, True)["message"].startswith("openai-whisper-base needs")
    assert launched == []

    result = api.start_build({"models": ["parakeet-v3-int8"]}, True)
    assert result["ok"] is True and result["folder"] == str(source_folder / "Builds" / "AUTT")
    command, kwargs = launched[0]
    assert command[:4] == ["uv.exe", "run", "--no-sync", "python"]
    assert command[5:7] == ["--prepare", "--yes"]
    assert command[-2:] == ["--model", "parakeet-v3-int8"]
    assert kwargs["cwd"] == str(source_folder) and kwargs["env"]["PYTHONUNBUFFERED"] == "1"
    assert offline.last_online_action().reason.startswith("build the AUTT app")

    assert wait_for(lambda: window.find("build", done=True))
    assert [e["line"] for e in window.find("build") if "line" in e] == ["Step 1 of 3: no models to download.", "Done in 50 s."]
    assert window.find("build", done=True)[0]["ok"] is True
    assert api.build_info()["running"] is False


def test_stopping_a_build_kills_its_process_tree(build, source_folder):
    release, killed = threading.Event(), []
    process = FakeBuildProcess(["Step 2 of 3: packing...\n"], code=1, release=release)
    api, window = build(build_popen=lambda command, **kwargs: process,
                        kill_tree=lambda pid: (killed.append(pid), release.set()))
    api.bootstrap()

    assert api.start_build({}, True)["ok"] is True
    assert api.start_build({}, True) == {"ok": False, "message": "A build is already running."}
    assert api.build_info()["running"] is True
    assert api.cancel_build() == {"ok": True}

    assert wait_for(lambda: window.find("build", done=True))
    done = window.find("build", done=True)[0]
    assert killed == [4321] and done["cancelled"] is True and done["ok"] is False
    assert api.cancel_build() == {"ok": False, "message": "No build is running."}


def test_build_rechecks_disk_space_before_uv_can_install_anything(build, source_folder, monkeypatch):
    monkeypatch.setattr(app_build, "free_mb", lambda folder: 10_000)
    launched = []

    def popen(*args, **kwargs):
        launched.append(args)
        return FakeBuildProcess([])

    api, _ = build(build_popen=popen)
    assert api.build_info()["free_mb"] == 10_000
    monkeypatch.setattr(app_build, "free_mb", lambda folder: 0)

    result = api.start_build({"models": ["parakeet-v3-int8"]}, True)

    assert result["ok"] is False
    assert "Not enough free disk space" in result["message"]
    assert launched == []


def test_a_packaged_app_offers_no_build(build, monkeypatch):
    api, _ = build()
    monkeypatch.setattr(sys, "frozen", True, raising=False)

    info = api.build_info()

    assert info["available"] is False and info["running"] is False and "out_dir" not in info
    assert "source folder" in info["reason"]


def test_the_icon_picker_accepts_only_pictures(build, tmp_path):
    api, window = build()
    picture = tmp_path / "logo.png"
    picture.write_bytes(b"png")

    window.dialog_result = (str(picture),)
    assert api.pick_icon() == {"ok": True, "path": str(picture), "name": "logo.png"}
    assert window.dialogs[-1][1]["file_types"] == ("Pictures (*.png;*.jpg;*.jpeg;*.ico)",)
    window.dialog_result = (str(tmp_path / "logo.gif"),)
    assert api.pick_icon() == {"ok": False, "message": "The icon must be a .ico, .png, .jpg or .jpeg file."}
    window.dialog_result = None
    assert api.pick_icon() == {"ok": False, "cancelled": True}


@pytest.mark.parametrize(("rms", "level"), [(0.0, 0.0), (0.001, 0.0), (10 ** (-30 / 20), 0.5), (1.0, 1.0)])
def test_the_record_ring_level_is_on_a_decibel_scale(rms, level):
    meter = _MeteredSource(FakeSource(np.full(FRAME, rms, np.float32)))
    list(meter.frames())
    assert meter.level() == pytest.approx(level, abs=0.001)


def _read_clipboard() -> str | None:
    import ctypes
    from ctypes import wintypes

    user32, kernel32 = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.GetClipboardData.argtypes = [wintypes.UINT]
    user32.GetClipboardData.restype = wintypes.HANDLE
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    assert wait_for(lambda: user32.OpenClipboard(None), timeout=2)
    try:
        handle = user32.GetClipboardData(clipboard.CF_UNICODETEXT)
        pointer = kernel32.GlobalLock(handle) if handle else None
        if not pointer:
            return None  # the clipboard holds no text
        try:
            return ctypes.wstring_at(pointer)
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()


@pytest.mark.skipif(
    sys.platform != "win32" or os.environ.get("AUTT_TEST_CLIPBOARD") != "1",
    reason="uses the real Windows clipboard; run with AUTT_TEST_CLIPBOARD=1",
)
def test_copy_text_puts_unicode_on_the_windows_clipboard():
    before = _read_clipboard()
    text = "AUTT copy check: café, தமிழ், हिन्दी\r\nsecond line"
    try:
        clipboard.copy_text(text)
        assert _read_clipboard() == text
    finally:
        if before is not None:
            clipboard.copy_text(before)  # give the user their clipboard text back
