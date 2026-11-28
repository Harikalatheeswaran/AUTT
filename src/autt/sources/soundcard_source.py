from __future__ import annotations

import re
import threading
from typing import Callable, Iterator

import numpy as np

from ..audio import AudioDeviceOption, resolve_capture_device
from .base import FRAME, SAMPLE_RATE, AudioUnavailable

BLOCK_S = 0.1  # size of the buffer the device fills; frames are read from it 32 ms at a time
RECONNECT_TRIES = 3  # in a row, without a stable stretch of audio in between
STABLE_FRAMES = 31  # about one second of audio counts as "the device is working again"

_WINDOWS_ERRORS = {
    "0x88890004": "Windows reset the audio device (it was unplugged, disabled or reconfigured)",
    "0x8889000a": "another app is using the device exclusively",
    "0x88890008": "the device does not support 16 kHz capture",
    "0x80070005": "Windows blocked access to the device",
}


def explain(error: Exception) -> str:
    """A Windows audio error in words; unknown errors keep their own text."""
    text = str(error)
    code = re.search(r"0x[0-9a-fA-F]+", text)
    return _WINDOWS_ERRORS.get(code.group(0).lower(), text) if code else text


class SoundcardSource:
    """Captures one microphone, or the sound a speaker is playing (WASAPI loopback), until ``close()``.

    Windows is asked for 16 kHz mono directly (the recorder sets the auto-convert flags), so the resampling
    and the stereo-to-mono mix are done by the operating system and this class has no resampling code.

    Windows sometimes resets an audio device in the middle of a recording (seen on a laptop microphone array,
    error 0x88890004). The source then reopens it, a few times, and carries on; ``reopened`` counts how often.
    The seconds lost in the reset are simply missing from the recording.
    """

    def __init__(
        self,
        device: AudioDeviceOption | None = None,
        *,
        kind: str = "microphone",
        resolver: Callable = resolve_capture_device,
        retry_delay_s: float = 0.3,
    ) -> None:
        self._device, self._resolver, self._retry_delay_s = device, resolver, retry_delay_s
        self._kind = device.kind if device else kind
        self._closed = threading.Event()
        self.reopened = 0
        if device:
            self.label = device.label
        else:
            self.label = "Default speaker output" if self._kind == "system" else "Default microphone"

    def close(self) -> None:
        self._closed.set()

    def frames(self) -> Iterator[np.ndarray]:
        if self._closed.is_set():
            return
        stream = self._start()  # a failure on the very first open is reported at once
        tries, stable = 0, 0
        while True:
            failure = None
            try:
                recorder = stream[1]
                while not self._closed.is_set():
                    block = recorder.record(numframes=FRAME)
                    stable += 1
                    if stable == STABLE_FRAMES:
                        tries = 0
                    yield np.array(block, dtype=np.float32).reshape(-1)  # a copy: the driver reuses its buffer
            except Exception as exc:
                failure = exc
            finally:
                self._release(stream[0])
            if failure is None:
                return
            stable, stream = 0, None
            while stream is None:
                if tries >= RECONNECT_TRIES:
                    raise AudioUnavailable(
                        f"“{self.label}” stopped delivering sound: {explain(failure)}. "
                        f"I tried to reconnect {RECONNECT_TRIES} times without success."
                    ) from failure
                tries += 1
                if self._closed.wait(self._retry_delay_s):
                    return
                try:
                    stream = self._start()
                except AudioUnavailable as exc:
                    failure = exc.__cause__ or exc
            self.reopened += 1

    def _start(self):
        """Open the device and start it. Returns (context manager to release later, recorder)."""
        context = None
        try:
            mic, _channels, _rate, _kind = self._resolver(self._kind, self._device)
            context = mic.recorder(samplerate=SAMPLE_RATE, channels=1, blocksize=int(SAMPLE_RATE * BLOCK_S))
            return context, context.__enter__()
        except Exception as exc:
            if context is not None:
                self._release(context)
            raise self._unavailable(exc) from exc

    @staticmethod
    def _release(context) -> None:
        try:
            context.__exit__(None, None, None)
        except Exception:
            pass  # stopping a device that Windows already reset fails; the real cause is reported elsewhere

    def _unavailable(self, cause: Exception) -> AudioUnavailable:
        if self._kind == "system":
            return AudioUnavailable(
                f"Could not capture the sound of “{self.label}” ({explain(cause)}). Check that the output device is "
                "enabled and that no app has taken exclusive control of it (Sound settings > Device properties)."
            )
        return AudioUnavailable(
            f"Could not open the microphone “{self.label}” ({explain(cause)}). Check that it is connected, that no "
            "other app is using it exclusively, and that Windows lets desktop apps use it "
            "(Settings > Privacy & security > Microphone)."
        )
