from __future__ import annotations

import pytest

from autt import languages

PARAKEET_25 = {
    "bg", "hr", "cs", "da", "nl", "en", "et", "fi", "fr", "de", "el", "hu", "it",
    "lv", "lt", "mt", "pl", "pt", "ro", "sk", "sl", "es", "sv", "ru", "uk",
}  # nvidia/parakeet-tdt-0.6b-v3 model card


def test_parakeet_covers_exactly_the_25_published_languages():
    covered = {lang.code for lang in languages.languages_for("parakeet")}
    assert covered == PARAKEET_25


def test_whisper_engines_cover_every_code_faster_whisper_knows():
    tokenizer = pytest.importorskip("faster_whisper.tokenizer")
    known = set(tokenizer._LANGUAGE_CODES)
    for engine in ("faster-whisper", "openai-whisper", "openai-api"):
        assert {lang.code for lang in languages.languages_for(engine)} == known


def test_owner_languages_need_whisper_not_parakeet():
    assert languages.engines_for("ta") == ("faster-whisper", "openai-whisper", "openai-api")
    assert languages.engines_for("hi") == ("faster-whisper", "openai-whisper", "openai-api")
    assert languages.engines_for("en")[0] == "parakeet"


def test_recommend_prefers_parakeet_when_it_covers_the_language():
    assert languages.recommend("en") == "parakeet"
    assert languages.recommend("de") == "parakeet"
    assert languages.recommend("ta") == "faster-whisper"
    assert languages.recommend("xx") is None


def test_names_and_codes():
    assert languages.language_name("ta") == "Tamil"
    assert languages.language_name("xx") is None
    codes = [lang.code for lang in languages.all_languages()]
    assert len(codes) == len(set(codes))
    assert codes[0] == "en"
    assert all(lang.name for lang in languages.all_languages())


def test_check_explains_a_mismatch_and_names_the_fix():
    assert languages.check("parakeet", "en") is None
    assert languages.check("parakeet", "auto") is None
    assert languages.check("faster-whisper", "ta") is None
    message = languages.check("parakeet", "ta")
    assert message is not None and "Tamil" in message and "faster-whisper" in message


def test_language_hint_is_only_sent_when_it_helps():
    assert languages.hint_for("auto", supports_hint=True) is None
    assert languages.hint_for("en", supports_hint=False) is None
    assert languages.hint_for("en", supports_hint=True) == "en"
