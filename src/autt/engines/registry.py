"""The engines AUTT knows about, and which of them can run on this computer."""
from __future__ import annotations

import importlib
import importlib.util
from dataclasses import dataclass
from typing import Callable

from .. import paths
from .base import Engine, EngineInfo, EngineUnavailable

DEFAULT_ENGINE = "parakeet"
# A packaged app cannot install Python packages into itself, so the uv command would be no help there.
NOT_IN_BUILD = "Not included in this build of AUTT. Build it again with openai-whisper ticked, or run AUTT from source."

ModuleExists = Callable[[str], bool]


def _module_exists(module: str) -> bool:
    try:
        return importlib.util.find_spec(module) is not None
    except (ImportError, ValueError):
        return False


@dataclass(frozen=True)
class _Spec:
    name: str
    label: str
    modules: tuple[str, ...]
    size_mb: int
    online: bool
    supports_language_hint: bool
    install_extra: str | None
    hint: str
    factory: str  # "module:Class", imported only when the engine is actually created


_SPECS = (
    _Spec("parakeet", "Parakeet V3 (default, fastest)", ("onnx_asr", "onnxruntime"), 0, False, False, None,
          "Fast, offline, 25 European languages including English.",
          "autt.engines.parakeet:ParakeetEngine"),
    _Spec("faster-whisper", "faster-whisper", ("faster_whisper",), 0, False, True, None,
          "Offline, 100 languages including Tamil and Hindi. Slower than Parakeet.",
          "autt.engines.faster_whisper:FasterWhisperEngine"),
    _Spec("openai-whisper", "openai-whisper (optional)", ("whisper", "torch"), 627, False, True, "whisper-legacy",
          "Optional fallback. Installs torch and openai-whisper (about 627 MB), then runs fully offline.",
          "autt.engines.openai_whisper:OpenAIWhisperEngine"),
    _Spec("openai-api", "OpenAI API (online, optional)", ("openai",), 0, True, True, None,
          "Optional and ONLINE: sends your audio to OpenAI. Needs OPENAI_API_KEY and your confirmation.",
          "autt.engines.openai_api:OpenAIApiEngine"),
)
_BY_NAME = {spec.name: spec for spec in _SPECS}
_ALIASES = {"offline": "parakeet", "api": "openai-api"}


def resolve_name(name: str) -> str:
    """Normalise a user-typed engine name; old --engine values (offline, api) still work."""
    cleaned = name.strip().lower().replace("_", "-")
    return _ALIASES.get(cleaned, cleaned)


def _left_out_of_build(spec: _Spec, installed: bool) -> bool:
    return spec.install_extra is not None and not installed and paths.is_frozen()


def available_engines(module_exists: ModuleExists = _module_exists) -> list[EngineInfo]:
    infos = []
    for spec in _SPECS:
        installed = all(module_exists(module) for module in spec.modules)
        left_out = _left_out_of_build(spec, installed)
        infos.append(EngineInfo(
            name=spec.name,
            label=spec.label,
            installed=installed,
            size_mb=spec.size_mb,
            online=spec.online,
            supports_language_hint=spec.supports_language_hint,
            install_extra=None if left_out else spec.install_extra,
            hint=NOT_IN_BUILD if left_out else spec.hint,
        ))
    return infos


def get_engine(name: str, module_exists: ModuleExists = _module_exists, model_id: str | None = None) -> Engine:
    """Create (but do not load) an engine, or explain why it cannot run."""
    resolved = resolve_name(name)
    spec = _BY_NAME.get(resolved)
    if spec is None:
        known = ", ".join(s.name for s in _SPECS)
        raise EngineUnavailable(name, f"unknown engine. Choose one of: {known}.")
    if not all(module_exists(module) for module in spec.modules):
        if _left_out_of_build(spec, installed=False):
            raise EngineUnavailable(spec.name, NOT_IN_BUILD)
        extra = f" Install it with: uv sync --extra {spec.install_extra}" if spec.install_extra else ""
        raise EngineUnavailable(spec.name, f"{spec.hint}{extra}")
    module_name, class_name = spec.factory.split(":")
    engine_class = getattr(importlib.import_module(module_name), class_name)
    return engine_class(model_id=model_id)
