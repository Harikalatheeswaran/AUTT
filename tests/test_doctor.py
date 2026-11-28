from __future__ import annotations

import importlib.metadata
import wave
from pathlib import Path

import numpy as np
import pytest

from autt import doctor
from autt.doctor import DoctorProbes, check_engine, run


def probes(
    *,
    python=(3, 14, 2),
    packages=None,
    webview="134.0.3124.93",
    permission="allowed",
    devices=None,
    models=None,
    platform="win32",
):
    return DoctorProbes(
        python_version=lambda: python,
        packages=lambda: packages or {"rich": True, "soundcard": True},
        webview2_version=lambda: webview,
        microphone_permission=lambda: permission,
        audio_devices=lambda: devices if devices is not None else ["Microphone Array"],
        model_status=lambda: models if models is not None else [("parakeet-v3-int8", True)],
        platform=platform,
    )


def test_doctor_reports_offline_status_and_injected_local_checks():
    lines = []

    assert run([], probes=probes(), out=lines.append) == 0
    output = "\n".join(lines)
    assert "Mode: OFFLINE" in output
    assert "Python 3.14.2" in output
    assert "WebView2 Runtime 134.0.3124.93" in output
    assert "Windows microphone permission: allowed" in output
    assert "Audio devices detected: 1" in output
    assert "Model: parakeet-v3-int8" in output


def test_doctor_returns_nonzero_and_explains_blockers():
    lines = []
    missing = probes(
        python=(3, 11, 9),
        packages={"rich": True, "soundcard": False},
        webview=None,
        permission="denied",
        devices=[],
        models=[("parakeet-v3-int8", False)],
    )

    assert run([], probes=missing, out=lines.append) == 1
    output = "\n".join(lines)
    for expected in ("Python 3.11.9", "Package: soundcard", "WebView2 Runtime", "permission: denied",
                     "Audio devices detected: 0", "Download a model"):
        assert expected in output


def test_doctor_imports_each_package_and_reports_one_that_is_present_but_broken(monkeypatch):
    def fake_import(module):
        if module == "onnx_asr":  # what a packaged app without onnx-asr's metadata does
            raise importlib.metadata.PackageNotFoundError("onnx-asr")
        if module == "pynput":
            raise ModuleNotFoundError("No module named 'pynput'", name="pynput")

    monkeypatch.setattr(doctor.importlib, "import_module", fake_import)
    status = doctor._packages()
    assert status["onnx-asr"] == "No package metadata was found for onnx-asr"
    assert status["pynput"] is False
    assert status["rich"] is True

    lines = []
    assert run([], probes=probes(packages=status), out=lines.append) == 1
    assert "[FAILED] Package: onnx-asr: No package metadata was found for onnx-asr" in lines
    assert "[MISSING] Package: pynput" in lines
    assert "[OK] Package: rich" in lines


def test_doctor_does_not_run_windows_probes_on_other_platforms():
    lines = []
    checks = probes(platform="linux", webview=None, permission="unsupported")

    assert run([], probes=checks, out=lines.append) == 0
    output = "\n".join(lines)
    assert "require Windows" in output
    assert "WebView2 Runtime" not in output
    assert not any(line.startswith("[UNKNOWN] Windows microphone permission:") for line in lines)


def test_the_engine_check_runs_only_when_asked_and_its_failure_fails_the_doctor():
    calls = []

    def engine_check(name, wav, *, out):
        calls.append((name, wav))
        out(f"[FAILED] Engine {name}: boom")
        return False

    assert run([], probes=probes(), out=[].append, engine_check=engine_check) == 0
    assert run(["--engine"], probes=probes(), out=[].append, engine_check=engine_check) == 1
    assert run(["--engine", "faster-whisper"], probes=probes(), out=[].append, engine_check=engine_check) == 1
    assert run(["--wav", "clip.wav"], probes=probes(), out=[].append, engine_check=engine_check) == 1
    assert calls == [("parakeet", None), ("faster-whisper", None), ("parakeet", Path("clip.wav"))]


class FakeVAD:
    def feed(self, frame):
        return np.zeros(len(frame) // 512, np.float32)


class FakeEngine:
    def __init__(self, error: Exception | None = None) -> None:
        self.error, self.closed, self.audio = error, False, None

    def load(self) -> None:
        if self.error is not None:
            raise self.error

    def transcribe(self, audio):
        self.audio = audio
        return " please send me the report today "

    def close(self) -> None:
        self.closed = True


def test_check_engine_times_the_load_and_the_transcription_of_a_wav(tmp_path):
    clip = tmp_path / "clip.wav"
    with wave.open(str(clip), "wb") as out:  # half a second of 8 kHz stereo, so it is downmixed and resampled
        out.setnchannels(2)
        out.setsampwidth(2)
        out.setframerate(8000)
        out.writeframes(np.zeros((4000, 2), np.int16).tobytes())
    engine, lines = FakeEngine(), []
    ticks = iter([10.0, 11.5, 20.0, 20.25])

    assert check_engine("offline", clip, out=lines.append, factory=lambda name: engine, vad_factory=FakeVAD,
                        clock=lambda: next(ticks))

    assert lines == ["[OK] Engine parakeet: loaded in 1.5 s; transcribed 0.5 s of audio in 0.25 s",
                     "  Text: please send me the report today"]
    assert engine.audio.dtype == np.float32 and len(engine.audio) == 8000 and engine.closed


def test_check_engine_reports_a_failure_in_words_and_still_closes_the_engine():
    broken, lines = FakeEngine(RuntimeError("the model file is damaged")), []

    assert not check_engine("faster-whisper", out=lines.append, factory=lambda name: broken, vad_factory=FakeVAD)

    assert lines == ["[FAILED] Engine faster-whisper: the model file is damaged"]
    assert broken.closed


def test_check_engine_never_sends_audio_to_the_online_engine():
    lines = []
    assert check_engine("api", out=lines.append, factory=lambda name: pytest.fail("the online engine was created"))
    assert lines[0].startswith("[INFO] Engine openai-api is online")
