"""The sound side: find the devices, listen on a background thread, keep the latest numbers.

Two threads take part, and they share exactly one object, the Meter, which guards itself with one lock:

    main thread    draws the line 20 times a second and waits for Ctrl+C
    level-reader   opens the device, then reads 50 ms blocks one after another until it is told to stop
"""

from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass
from typing import Callable

from .levels import FLOOR_DB, Reading, level_db

SAMPLE_RATE = 16000
BLOCK_FRAMES = 800  # 50 ms of sound: short enough to feel live, long enough to be a stable average


class AudioError(Exception):
    """Something about the sound devices that the user should read, not a traceback."""


@dataclass(frozen=True)
class Device:
    label: str
    kind: str  # "microphone", or "speaker" (we listen to what that speaker is playing: WASAPI loopback)
    id: str
    is_default: bool = False


_WINDOWS_ERRORS = {
    "0x88890004": "Windows reset the audio device (it was unplugged, disabled or changed)",
    "0x8889000a": "another program is using this device in exclusive mode",
    "0x88890008": "the device does not support 16 kHz capture",
    "0x80070005": "Windows blocked access to the device. Open Settings > Privacy & security > Microphone "
    "and let desktop apps use it",
}


def explain(error: Exception) -> str:
    """A Windows audio error code in words; an unknown error keeps its own text."""
    text = str(error) or type(error).__name__
    code = re.search(r"0x[0-9a-fA-F]{8}", text)
    sentence = _WINDOWS_ERRORS.get(code.group(0).lower()) if code else None
    return f"{sentence} (code {code.group(0).lower()})" if sentence else text


def _soundcard():
    try:
        import soundcard
    except ImportError as error:
        raise AudioError("The 'soundcard' package is missing. Run: uv sync") from error
    return soundcard


def _default_id(getter: Callable) -> str | None:
    try:
        return getter().id
    except Exception:
        return None  # no default device is a normal situation, not an error


def list_devices(sc=None) -> list[Device]:
    """Microphones first, then speakers; inside each group the Windows default comes first."""
    sc = sc or _soundcard()
    try:
        found = sc.all_microphones(include_loopback=True)
    except Exception as error:
        raise AudioError(f"Could not list the audio devices: {explain(error)}") from error
    default_mic, default_speaker = _default_id(sc.default_microphone), _default_id(sc.default_speaker)

    microphones: list[Device] = []
    speakers: list[Device] = []
    for item in found:
        loopback = bool(getattr(item, "isloopback", False))
        default_id = default_speaker if loopback else default_mic
        device = Device(item.name, "speaker" if loopback else "microphone", item.id, default_id == item.id)
        (speakers if loopback else microphones).append(device)

    devices = sorted(microphones, key=lambda d: not d.is_default) + sorted(speakers, key=lambda d: not d.is_default)
    if not devices:
        raise AudioError("No microphone or speaker was found. Check that one is plugged in and enabled in Windows.")
    return devices


def opener(device: Device, sc=None) -> Callable:
    """A function that opens the device when called, so the reader thread can do it on its own thread."""

    def open_device():
        return (sc or _soundcard()).get_microphone(id=device.id, include_loopback=True)

    return open_device


class Meter:
    """The numbers behind the bar. One thread writes with feed(), another reads with snapshot()."""

    def __init__(self, peak_hold_s: float = 1.5) -> None:
        self._hold = peak_hold_s
        self._lock = threading.Lock()
        self._level = self._peak = self._max = FLOOR_DB
        self._peak_at = 0.0
        self._seconds = 0.0
        self._blocks = 0
        self._error: str | None = None

    def feed(self, block, now: float | None = None) -> None:
        now = time.monotonic() if now is None else now
        db = level_db(block)  # the slow part is done before the lock is taken, so the lock is held for a moment
        with self._lock:
            self._level = db
            if db >= self._peak or now - self._peak_at > self._hold:
                self._peak, self._peak_at = db, now
            self._max = max(self._max, db)
            self._blocks += 1
            self._seconds += len(block) / SAMPLE_RATE

    def fail(self, message: str) -> None:
        with self._lock:
            self._error = message

    def snapshot(self) -> Reading:
        with self._lock:
            return Reading(self._level, self._peak, self._max, self._seconds, self._blocks, self._error)


class LevelReader:
    """Listens to one device on its own thread until stop(). It never raises: a failure ends up in the Meter."""

    def __init__(self, open_device: Callable, meter: Meter | None = None) -> None:
        self._open_device = open_device
        self.meter = meter or Meter()
        self._stopping = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is not None:
            raise RuntimeError("This LevelReader was already started; make a new one to listen again.")
        self._thread = threading.Thread(target=self._run, name="level-reader", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 2.0) -> None:
        self._stopping.set()
        if self._thread is not None:
            self._thread.join(timeout)  # a daemon thread: if a driver hangs, the program can still exit

    def is_alive(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def snapshot(self) -> Reading:
        return self.meter.snapshot()

    def _run(self) -> None:
        try:
            # Opened here, not in the caller: Windows audio objects belong to the thread that created them.
            device = self._open_device()
            with device.recorder(samplerate=SAMPLE_RATE, channels=1, blocksize=BLOCK_FRAMES * 2) as recorder:
                while not self._stopping.is_set():
                    self.meter.feed(recorder.record(numframes=BLOCK_FRAMES))
        except Exception as error:
            self.meter.fail(explain(error))
