from __future__ import annotations

import sys

import pytest

from autt.engines import registry
from autt.engines.base import EngineUnavailable

EVERYTHING = lambda module: True  # noqa: E731
NO_TORCH = lambda module: module not in {"torch", "whisper"}  # noqa: E731


def test_the_four_engines_in_dropdown_order_with_parakeet_first():
    names = [info.name for info in registry.available_engines(EVERYTHING)]
    assert names == ["parakeet", "faster-whisper", "openai-whisper", "openai-api"]
    assert registry.DEFAULT_ENGINE == "parakeet"


def test_only_the_openai_api_is_online():
    online = {i.name: i.online for i in registry.available_engines(EVERYTHING)}
    assert online == {"parakeet": False, "faster-whisper": False, "openai-whisper": False, "openai-api": True}


def test_missing_torch_marks_openai_whisper_as_not_installed_with_a_hint():
    infos = {i.name: i for i in registry.available_engines(NO_TORCH)}
    legacy = infos["openai-whisper"]
    assert legacy.installed is False
    assert legacy.install_extra == "whisper-legacy"
    assert legacy.size_mb == 627
    assert "627" in legacy.hint and "offline" in legacy.hint.lower()
    assert infos["parakeet"].installed and infos["faster-whisper"].installed
    assert infos["parakeet"].install_extra is None and infos["parakeet"].size_mb == 0


def test_a_packaged_app_says_openai_whisper_was_left_out_instead_of_a_uv_command(monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    legacy = next(i for i in registry.available_engines(NO_TORCH) if i.name == "openai-whisper")
    assert legacy.install_extra is None and legacy.hint == registry.NOT_IN_BUILD
    with pytest.raises(EngineUnavailable, match="Not included in this build"):
        registry.get_engine("openai-whisper", module_exists=NO_TORCH)


def test_language_hint_support_matches_the_measurements():
    hints = {i.name: i.supports_language_hint for i in registry.available_engines(EVERYTHING)}
    assert hints["parakeet"] is False  # onnx-asr ignores it for Parakeet (spike S3)
    assert hints["faster-whisper"] is True


@pytest.mark.parametrize("alias, expected", [
    ("offline", "parakeet"), ("api", "openai-api"), ("Parakeet", "parakeet"),
    ("faster_whisper", "faster-whisper"), ("  openai-whisper ", "openai-whisper"),
])
def test_old_and_loose_names_resolve(alias, expected):
    assert registry.resolve_name(alias) == expected


def test_unknown_engine_is_unavailable():
    with pytest.raises(EngineUnavailable) as info:
        registry.get_engine("nope", module_exists=EVERYTHING)
    assert "nope" in str(info.value)


def test_engine_with_a_missing_component_explains_how_to_get_it():
    with pytest.raises(EngineUnavailable) as info:
        registry.get_engine("openai-whisper", module_exists=NO_TORCH)
    assert "whisper-legacy" in info.value.hint
