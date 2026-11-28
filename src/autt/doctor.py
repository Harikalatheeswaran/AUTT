"""Local diagnostics for the offline-first CLI and Windows GUI prerequisites."""
from __future__ import annotations

import argparse
import importlib
import sys
import time
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import numpy as np

from . import models, paths
from .audio import AudioError, list_audio_devices

SAMPLE_RATE = 16000

# True: imports. False: not installed. A string: installed but importing it fails, with the reason.
PackageProbe = Callable[[], dict[str, bool | str]]
ModelProbe = Callable[[], list[tuple[str, bool]]]


@dataclass(frozen=True)
class DoctorProbes:
    python_version: Callable[[], tuple[int, int, int]]
    packages: PackageProbe
    webview2_version: Callable[[], str | None]
    microphone_permission: Callable[[], str]
    audio_devices: Callable[[], list[str]]
    model_status: ModelProbe
    platform: str


def _python_version() -> tuple[int, int, int]:
    return sys.version_info[:3]


def _packages() -> dict[str, bool | str]:
    modules = {
        "rich": "rich",
        "numpy": "numpy",
        "onnxruntime": "onnxruntime",
        "onnx-asr": "onnx_asr",
        "faster-whisper": "faster_whisper",
        "huggingface_hub": "huggingface_hub",
        "platformdirs": "platformdirs",
        "soundcard": "soundcard",
        "pynput": "pynput",
        "pywebview": "webview",
        "openai": "openai",
    }
    # Really import each one (about 1.5 s in total): finding the files is not enough, because a package
    # can be present and still fail to load, for example in a packaged app that lacks its metadata.
    results: dict[str, bool | str] = {}
    for label, module in modules.items():
        try:
            importlib.import_module(module)
            results[label] = True
        except ModuleNotFoundError as exc:
            results[label] = False if exc.name == module else f"{exc}"
        except Exception as exc:  # any failure while loading counts, with its message
            results[label] = f"{exc}" or type(exc).__name__
    return results


def _webview2_version() -> str | None:
    if sys.platform != "win32":
        return None
    import winreg

    registry_paths = (
        (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\EdgeUpdate\Clients"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\EdgeUpdate\Clients"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients"),
    )
    for root, path in registry_paths:
        try:
            with winreg.OpenKey(root, path) as clients:
                index = 0
                while True:
                    try:
                        client_id = winreg.EnumKey(clients, index)
                    except OSError:
                        break
                    index += 1
                    try:
                        with winreg.OpenKey(clients, client_id) as client:
                            name = winreg.QueryValueEx(client, "name")[0]
                            version = winreg.QueryValueEx(client, "pv")[0]
                    except OSError:
                        continue
                    if "webview2" in str(name).casefold() and version and version != "0.0.0.0":
                        return str(version)
        except OSError:
            continue
    return None


def _microphone_permission() -> str:
    if sys.platform != "win32":
        return "unsupported"
    import winreg

    path = r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
            value = str(winreg.QueryValueEx(key, "Value")[0]).casefold()
    except FileNotFoundError:
        return "unknown"
    except OSError:
        return "unknown"
    if value in ("allow", "allowed"):
        return "allowed"
    if value in ("deny", "denied"):
        return "denied"
    return "unknown"


def _audio_devices() -> list[str]:
    try:
        return [device.display for device in list_audio_devices()]
    except AudioError:
        raise


def _model_status() -> list[tuple[str, bool]]:
    return [(spec.id, models.is_downloaded(spec)) for spec in models.catalog()]


def default_probes() -> DoctorProbes:
    return DoctorProbes(
        python_version=_python_version,
        packages=_packages,
        webview2_version=_webview2_version,
        microphone_permission=_microphone_permission,
        audio_devices=_audio_devices,
        model_status=_model_status,
        platform=sys.platform,
    )


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="autt doctor", description="Check AUTT's local runtime and audio setup.")
    parser.add_argument(
        "--engine", nargs="?", const="parakeet", default=None, metavar="NAME",
        help="Also load a speech engine and transcribe a clip with it (default: parakeet). Stays offline.",
    )
    parser.add_argument("--wav", type=Path, default=None, help="A 16-bit WAV file to transcribe (implies --engine).")
    return parser


def read_wav(path: Path) -> np.ndarray:
    """A 16-bit PCM WAV file as 16 kHz mono float32, the audio every engine expects."""
    with wave.open(str(path), "rb") as clip:
        if clip.getsampwidth() != 2:
            raise ValueError(f"{path.name} is not 16-bit PCM audio")
        rate, channels = clip.getframerate(), clip.getnchannels()
        samples = np.frombuffer(clip.readframes(clip.getnframes()), np.int16).reshape(-1, channels).mean(axis=1) / 32768
    if rate == SAMPLE_RATE or not len(samples):
        return samples.astype(np.float32)
    count = int(len(samples) * SAMPLE_RATE / rate)
    positions = np.linspace(0, 1, count, endpoint=False)
    return np.interp(positions, np.linspace(0, 1, len(samples), endpoint=False), samples).astype(np.float32)


def check_engine(
    name: str,
    wav: Path | None = None,
    *,
    out: Callable[[str], None] = print,
    factory: Callable[..., object] | None = None,
    vad_factory: Callable[[], object] | None = None,
    clock: Callable[[], float] = time.perf_counter,
) -> bool:
    """Load an engine and transcribe ``wav`` (or one second of silence). True when it worked."""
    from .engines import registry
    from .vad_onnx import StreamVAD

    name = registry.resolve_name(name)
    if name == "openai-api":
        out("[INFO] Engine openai-api is online, so the doctor does not test it: it never sends audio anywhere.")
        return True
    engine = None
    try:
        audio = read_wav(wav) if wav is not None else np.zeros(SAMPLE_RATE, np.float32)
        (vad_factory or StreamVAD)().feed(np.zeros(4 * 512, np.float32))  # proves the voice detector loads
        engine = (factory or registry.get_engine)(name)
        started = clock()
        engine.load()
        loaded = clock() - started
        started = clock()
        text = engine.transcribe(audio)
        took = clock() - started
    except Exception as exc:  # the point of the check is to report any failure in words
        out(f"[FAILED] Engine {name}: {exc}")
        return False
    finally:
        if engine is not None:
            engine.close()
    out(f"[OK] Engine {name}: loaded in {loaded:.1f} s; transcribed {len(audio) / SAMPLE_RATE:.1f} s of audio in {took:.2f} s")
    if wav is not None:
        out(f"  Text: {text.strip() or '(no speech found)'}")
    return True


def run(
    argv: list[str] | None = None,
    *,
    probes: DoctorProbes | None = None,
    out: Callable[[str], None] = print,
    engine_check: Callable[..., bool] = check_engine,
) -> int:
    args = _parser().parse_args(argv)
    checks = probes or default_probes()
    failed = False
    out("AUTT Doctor")
    out("Mode: OFFLINE")

    version = checks.python_version()
    supported = version >= (3, 12, 0)
    out(f"[{'OK' if supported else 'MISSING'}] Python {version[0]}.{version[1]}.{version[2]} (requires 3.12+)")
    failed |= not supported

    package_status = checks.packages()
    for name in sorted(package_status):
        status = package_status[name]
        if status is True:
            out(f"[OK] Package: {name}")
        elif status is False:
            out(f"[MISSING] Package: {name}")
        else:
            out(f"[FAILED] Package: {name}: {status}")
    failed |= any(status is not True for status in package_status.values())

    if checks.platform != "win32":
        out("[INFO] WebView2 and Windows microphone permission checks require Windows.")
    else:
        webview_version = checks.webview2_version()
        out(
            f"[{'OK' if webview_version else 'MISSING'}] WebView2 Runtime"
            + (f" {webview_version}" if webview_version else " (install the Evergreen Runtime)")
        )
        failed |= webview_version is None

        permission = checks.microphone_permission()
        permission_status = {"allowed": "OK", "denied": "BLOCKED"}.get(permission, "UNKNOWN")
        out(
            f"[{permission_status}] Windows microphone permission: {permission}. "
            "Check Settings > Privacy & security > Microphone (ms-settings:privacy-microphone)."
        )
        failed |= permission == "denied"

    try:
        devices = checks.audio_devices()
    except AudioError as exc:
        devices = []
        out(f"[MISSING] Audio devices: {exc}")
        failed = True
    else:
        out(f"[{'OK' if devices else 'MISSING'}] Audio devices detected: {len(devices)}")
        for device in devices:
            out(f"  {device}")
        failed |= not devices

    models_found = checks.model_status()
    for model_id, downloaded in models_found:
        out(f"[{'OK' if downloaded else 'MISSING'}] Model: {model_id}")
    if models_found and not any(downloaded for _, downloaded in models_found):
        out(f"  Download a model with `{paths.cli_command()} setup` before transcribing.")
        failed = True

    if args.engine is not None or args.wav is not None:
        failed |= not engine_check(args.engine or "parakeet", args.wav, out=out)

    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(run())
