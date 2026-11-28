from __future__ import annotations

from pathlib import Path

from autt import paths

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_data_dir_honours_override(monkeypatch, tmp_path):
    monkeypatch.setenv("AUTT_DATA_DIR", str(tmp_path / "data"))
    assert paths.data_dir() == tmp_path / "data"


def test_default_data_dir_is_not_doubled(monkeypatch):
    monkeypatch.delenv("AUTT_DATA_DIR", raising=False)
    # %LOCALAPPDATA%\AUTT, not %LOCALAPPDATA%\AUTT\AUTT
    assert paths.data_dir().name == "AUTT"
    assert paths.data_dir().parent.name != "AUTT"


def test_models_dir_defaults_under_data_dir_and_can_be_overridden(monkeypatch, tmp_path):
    monkeypatch.setenv("AUTT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("AUTT_MODELS_DIR", raising=False)
    assert paths.models_dir() == tmp_path / "data" / "models"
    monkeypatch.setenv("AUTT_MODELS_DIR", str(tmp_path / "elsewhere"))
    assert paths.models_dir() == tmp_path / "elsewhere"


def test_path_helpers_do_not_create_folders(monkeypatch, tmp_path):
    monkeypatch.setenv("AUTT_DATA_DIR", str(tmp_path / "data"))
    paths.models_dir()
    paths.settings_path()
    paths.audio_dir()
    assert not (tmp_path / "data").exists()


def _fake_checkout(root: Path) -> Path:
    (root / "src" / "autt").mkdir(parents=True)
    (root / "pyproject.toml").write_text("[project]\nname='autt'\n", encoding="utf-8")
    module = root / "src" / "autt" / "paths.py"
    module.write_text("", encoding="utf-8")
    return module


def test_project_root_found_from_a_source_checkout(tmp_path):
    module = _fake_checkout(tmp_path / "AUTT")
    assert paths.project_root(module) == tmp_path / "AUTT"


def test_project_root_is_none_outside_a_checkout(tmp_path):
    (tmp_path / "site-packages" / "autt").mkdir(parents=True)
    module = tmp_path / "site-packages" / "autt" / "paths.py"
    module.write_text("", encoding="utf-8")
    assert paths.project_root(module) is None


def test_this_repo_is_detected_as_a_checkout():
    assert paths.project_root() == REPO_ROOT


def test_audio_dir_is_the_repo_audio_folder_in_a_checkout(monkeypatch):
    monkeypatch.delenv("AUTT_AUDIO_DIR", raising=False)
    assert paths.audio_dir() == REPO_ROOT / "Audio"


def test_audio_dir_falls_back_to_data_dir_when_installed(monkeypatch, tmp_path):
    monkeypatch.delenv("AUTT_AUDIO_DIR", raising=False)
    monkeypatch.setenv("AUTT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(paths, "project_root", lambda start=None: None)
    assert paths.audio_dir() == tmp_path / "data" / "Audio"


def test_audio_dir_honours_override(monkeypatch, tmp_path):
    monkeypatch.setenv("AUTT_AUDIO_DIR", str(tmp_path / "my-audio"))
    assert paths.audio_dir() == tmp_path / "my-audio"


def test_display_locations_are_relative_labels_not_operational_paths(monkeypatch, tmp_path):
    root, data = tmp_path / "renamed checkout", tmp_path / "different user" / "app-data"
    monkeypatch.setattr(paths, "project_root", lambda: root)
    monkeypatch.setenv("AUTT_DATA_DIR", str(data))
    assert paths.describe_location(root / "Audio") == {"label": "AUTT/Audio", "location": "Project folder"}
    assert paths.describe_location(data / "models") == {"label": "AUTT/models", "location": "User app data"}
    assert paths.describe_location(tmp_path / "custom" / "prefs.json") == {
        "label": "AUTT/prefs.json", "location": "Custom location",
    }


def test_packaged_location_labels_follow_the_executable(monkeypatch, tmp_path):
    import sys

    app = tmp_path / "portable app"
    monkeypatch.setattr(paths, "project_root", lambda: None)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(app / "AUTT.exe"))
    assert paths.describe_location(paths.bundled_models_dir()) == {
        "label": "AUTT/models", "location": "App folder",
    }
