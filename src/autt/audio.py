from __future__ import annotations

import io
import time
import wave
import threading
from dataclasses import dataclass
from typing import Any, List, Optional, Tuple


class AudioError(Exception):
    """Raised when audio capture fails."""


@dataclass(frozen=True)
class AudioDeviceOption:
    """A selectable audio source presented to the user."""

    label: str
    icon: str
    kind: str  # "system" (speaker loopback) or "microphone" (input device)
    device_id: Optional[str]  # soundcard device id; None means use the default
    channels: int
    sample_rate: int

    @property
    def display(self) -> str:
        return f"{self.icon} {self.label}"


def _wav_from_pcm(pcm_bytes: bytes, sample_rate: int, channels: int) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wave_file:
        wave_file.setnchannels(channels)
        wave_file.setsampwidth(2)
        wave_file.setframerate(sample_rate)
        wave_file.writeframes(pcm_bytes)
    return buffer.getvalue()


def _device_icon(name: str, kind: str) -> str:
    lowered = name.lower()
    is_headphone_like = (
        "headset" in lowered or "headphone" in lowered or "earphone" in lowered or "earbud" in lowered
    )
    if is_headphone_like:
        return "\U0001F3A7"  # headphones (works for both mic and speaker/loopback entries)
    if kind == "system":
        return "\U0001F50A"  # speaker
    return "\U0001F399"  # microphone


def list_audio_devices() -> List[AudioDeviceOption]:
    """Detect available audio sources for recording.

    Uses `soundcard`, which exposes both real microphones and "loopback"
    pseudo-microphones for each speaker/output device (the mechanism used to
    capture system audio, i.e. "what you hear"). Loopback capture works on
    Windows (WASAPI) out of the box; on Linux it needs a PulseAudio/Pipewire
    monitor source and on macOS a virtual device such as BlackHole.

    This list is always queried live from the OS (via Windows CoreAudio's
    "active endpoints" enumeration on Windows) and reflects whatever is
    currently plugged in/enabled - e.g. a headphone entry only appears while
    the headphones are actually connected (and the audio driver reports
    that), and disappears again the next time this is called after
    unplugging. If nothing is connected/active at all, an AudioError is
    raised instead of returning a fake/empty menu.
    """
    try:
        import soundcard as sc
    except ImportError as exc:
        raise AudioError("Missing dependency: install soundcard") from exc

    try:
        # Re-queries the OS every call, so unplugging/plugging devices
        # between runs (or before selecting a source) is picked up live.
        mics = sc.all_microphones(include_loopback=True)
    except Exception as exc:
        raise AudioError("Unable to query audio devices.") from exc

    try:
        default_speaker_id = sc.default_speaker().id
    except Exception:
        default_speaker_id = None
    try:
        default_mic_id = sc.default_microphone().id
    except Exception:
        default_mic_id = None

    options: List[AudioDeviceOption] = []
    for mic in mics:
        is_loopback = bool(getattr(mic, "isloopback", False))
        kind = "system" if is_loopback else "microphone"
        is_default = mic.id == (default_speaker_id if is_loopback else default_mic_id)

        label = f"System speaker ({mic.name})" if is_loopback else mic.name
        if is_default:
            label = f"{label} (default)"

        options.append(
            AudioDeviceOption(
                label=label,
                icon=_device_icon(mic.name, kind),
                kind=kind,
                device_id=mic.id,
                channels=2 if is_loopback else 1,
                sample_rate=48000,
            )
        )

    if not options:
        raise AudioError("No audio input or output devices were detected.")

    # System speakers first, defaults ahead of other devices within each group.
    def sort_key(option: AudioDeviceOption) -> Tuple[bool, bool]:
        return (option.kind != "system", not option.label.endswith("(default)"))

    options.sort(key=sort_key)
    return options


def resolve_capture_device(
    source: str,
    device_option: Optional[AudioDeviceOption] = None,
    channels: int = 1,
    sample_rate: int = 48000,
) -> Tuple[Any, int, int, str]:
    """Open the soundcard microphone/loopback device for the given source.

    Returns (mic, channels, sample_rate, kind). Shared by the batch recorder
    and the streaming pipeline so device handling stays in one place.
    """
    try:
        import soundcard as sc
    except ImportError as exc:
        raise AudioError("Missing dependency: install soundcard") from exc

    if device_option is not None:
        kind = device_option.kind
        device_id: Optional[str] = device_option.device_id
        channels = device_option.channels
        sample_rate = device_option.sample_rate
    else:
        kind = source
        device_id = None

    try:
        if kind == "system":
            speaker_id = device_id if device_id is not None else sc.default_speaker().id
            mic = sc.get_microphone(id=speaker_id, include_loopback=True)
        elif kind == "microphone":
            mic = sc.get_microphone(id=device_id) if device_id is not None else sc.default_microphone()
        else:
            raise AudioError(f"Unsupported audio source: {kind}")
    except AudioError:
        raise
    except Exception as exc:
        raise AudioError("Unable to access the selected audio device.") from exc

    return mic, channels, sample_rate, kind


def record_audio(
    stop_event: threading.Event,
    max_seconds: int,
    sample_rate: int = 48000,
    channels: int = 1,
    source: str = "microphone",
    device_option: Optional[AudioDeviceOption] = None,
) -> Tuple[bytes, float]:
    """Record audio until stop or max_seconds.

    source="microphone" (default) records from the default input device.
    source="system" captures whatever is playing on the default output
    device (loopback capture; works out of the box on Windows via WASAPI).

    Pass device_option (from list_audio_devices()) to target a specific
    device instead of the default one for the given source.
    """
    try:
        import numpy as np
    except ImportError as exc:
        raise AudioError("Missing dependency: install numpy") from exc

    mic, channels, sample_rate, kind = resolve_capture_device(
        source, device_option, channels=channels, sample_rate=sample_rate
    )

    # Small blocks keep us responsive to stop_event without busy-polling: each
    # recorder.record() call blocks until that many frames are available.
    blocksize = max(1, int(sample_rate * 0.05))
    frames: list = []
    start_time = time.monotonic()

    try:
        with mic.recorder(samplerate=sample_rate, channels=channels, blocksize=blocksize) as recorder:
            while not stop_event.is_set() and (time.monotonic() - start_time) < max_seconds:
                frames.append(recorder.record(numframes=blocksize))
    except Exception as exc:
        device_label = "system audio output" if kind == "system" else "microphone"
        raise AudioError(
            f"Unable to record audio. Check {device_label} availability and permissions."
        ) from exc

    duration = time.monotonic() - start_time
    if not frames:
        raise AudioError("No audio was captured.")

    pcm_float = np.concatenate(frames, axis=0)
    pcm_int16 = np.clip(pcm_float * 32767.0, -32768, 32767).astype(np.int16).tobytes()
    wav_bytes = _wav_from_pcm(pcm_int16, sample_rate, channels)
    return wav_bytes, duration


def has_max_time_elapsed(
    start_time: float, max_seconds: int, current_time: Optional[float] = None
) -> bool:
    now = current_time if current_time is not None else time.monotonic()
    return (now - start_time) >= max_seconds

