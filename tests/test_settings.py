from __future__ import annotations

import json

from autt.settings import Settings


def test_defaults_are_offline_friendly(tmp_path):
    settings = Settings.load(tmp_path / "missing.json")
    assert settings.engine == "parakeet"
    assert settings.language == "auto"
    assert settings.theme == "dark"
    assert settings.optional_extras == []


def test_round_trip(tmp_path):
    path = tmp_path / "settings.json"
    original = Settings(engine="faster-whisper", model="small", language="ta", theme="joker",
                        device="mic-1", optional_extras=["whisper-legacy"])
    original.save(path)
    assert Settings.load(path) == original


def test_the_old_dark_theme_name_migrates_without_losing_other_settings(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"theme": "super-dark", "language": "en", "device": "mic-2"}), encoding="utf-8")
    loaded = Settings.load(path)
    assert loaded.theme == "dark"
    assert loaded.language == "en" and loaded.device == "mic-2"
    loaded.save(path)
    assert json.loads(path.read_text(encoding="utf-8"))["theme"] == "dark"


def test_save_creates_parent_folder_and_leaves_no_temp_file(tmp_path):
    path = tmp_path / "nested" / "settings.json"
    Settings().save(path)
    assert path.is_file()
    assert [p.name for p in path.parent.iterdir()] == ["settings.json"]


def test_corrupt_json_gives_defaults(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text("{not json", encoding="utf-8")
    assert Settings.load(path) == Settings()


def test_non_object_json_gives_defaults(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text("[1, 2, 3]", encoding="utf-8")
    assert Settings.load(path) == Settings()


def test_unknown_keys_are_ignored(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"engine": "faster-whisper", "from_the_future": True}), encoding="utf-8")
    assert Settings.load(path).engine == "faster-whisper"


def test_wrong_types_fall_back_per_field(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"engine": 7, "theme": "neon-pink", "language": "hi",
                                "optional_extras": "whisper-legacy"}), encoding="utf-8")
    loaded = Settings.load(path)
    assert loaded.engine == Settings().engine
    assert loaded.theme == Settings().theme
    assert loaded.optional_extras == []
    assert loaded.language == "hi"
