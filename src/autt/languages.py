"""Which languages each engine can transcribe. Feeds the language dropdown and the Languages tab.

Parakeet V3 covers 25 European languages (NVIDIA model card). The Whisper family covers the 100 codes
that faster-whisper knows, including Tamil and Hindi.
"""
from __future__ import annotations

from dataclasses import dataclass

AUTO = "auto"

PARAKEET = "parakeet"
WHISPER_ENGINES = ("faster-whisper", "openai-whisper", "openai-api")

_PARAKEET_CODES = frozenset(
    "bg hr cs da nl en et fi fr de el hu it lv lt mt pl pt ro sk sl es sv ru uk".split()
)

_NAMES = {
    "af": "Afrikaans", "am": "Amharic", "ar": "Arabic", "as": "Assamese", "az": "Azerbaijani",
    "ba": "Bashkir", "be": "Belarusian", "bg": "Bulgarian", "bn": "Bengali", "bo": "Tibetan",
    "br": "Breton", "bs": "Bosnian", "ca": "Catalan", "cs": "Czech", "cy": "Welsh",
    "da": "Danish", "de": "German", "el": "Greek", "en": "English", "es": "Spanish",
    "et": "Estonian", "eu": "Basque", "fa": "Persian", "fi": "Finnish", "fo": "Faroese",
    "fr": "French", "gl": "Galician", "gu": "Gujarati", "ha": "Hausa", "haw": "Hawaiian",
    "he": "Hebrew", "hi": "Hindi", "hr": "Croatian", "ht": "Haitian Creole", "hu": "Hungarian",
    "hy": "Armenian", "id": "Indonesian", "is": "Icelandic", "it": "Italian", "ja": "Japanese",
    "jw": "Javanese", "ka": "Georgian", "kk": "Kazakh", "km": "Khmer", "kn": "Kannada",
    "ko": "Korean", "la": "Latin", "lb": "Luxembourgish", "ln": "Lingala", "lo": "Lao",
    "lt": "Lithuanian", "lv": "Latvian", "mg": "Malagasy", "mi": "Maori", "mk": "Macedonian",
    "ml": "Malayalam", "mn": "Mongolian", "mr": "Marathi", "ms": "Malay", "mt": "Maltese",
    "my": "Burmese", "ne": "Nepali", "nl": "Dutch", "nn": "Nynorsk", "no": "Norwegian",
    "oc": "Occitan", "pa": "Punjabi", "pl": "Polish", "ps": "Pashto", "pt": "Portuguese",
    "ro": "Romanian", "ru": "Russian", "sa": "Sanskrit", "sd": "Sindhi", "si": "Sinhala",
    "sk": "Slovak", "sl": "Slovenian", "sn": "Shona", "so": "Somali", "sq": "Albanian",
    "sr": "Serbian", "su": "Sundanese", "sv": "Swedish", "sw": "Swahili", "ta": "Tamil",
    "te": "Telugu", "tg": "Tajik", "th": "Thai", "tk": "Turkmen", "tl": "Tagalog",
    "tr": "Turkish", "tt": "Tatar", "uk": "Ukrainian", "ur": "Urdu", "uz": "Uzbek",
    "vi": "Vietnamese", "yi": "Yiddish", "yo": "Yoruba", "yue": "Cantonese", "zh": "Chinese",
}


@dataclass(frozen=True)
class Language:
    code: str
    name: str
    engines: tuple[str, ...]


def _engines_covering(code: str) -> tuple[str, ...]:
    return ((PARAKEET,) if code in _PARAKEET_CODES else ()) + WHISPER_ENGINES


def all_languages() -> list[Language]:
    """Every language, English first, then alphabetical by name."""
    ordered = sorted(_NAMES, key=lambda code: (code != "en", _NAMES[code]))
    return [Language(code, _NAMES[code], _engines_covering(code)) for code in ordered]


def languages_for(engine: str) -> list[Language]:
    return [lang for lang in all_languages() if engine in lang.engines]


def engines_for(code: str) -> tuple[str, ...]:
    return _engines_covering(code) if code in _NAMES else ()


def language_name(code: str) -> str | None:
    return _NAMES.get(code)


def recommend(code: str) -> str | None:
    """The engine to suggest for a language: Parakeet when it covers it (fastest), else faster-whisper."""
    covering = engines_for(code)
    return covering[0] if covering else None


def check(engine: str, code: str) -> str | None:
    """None if the engine can handle the language, else a plain-language reason and the fix."""
    if code == AUTO or code not in _NAMES or engine in engines_for(code):
        return None
    suggestion = recommend(code)
    return f"{engine} does not cover {_NAMES[code]}. Pick {suggestion} instead."


def hint_for(code: str, supports_hint: bool) -> str | None:
    """The language code to pass to an engine, or None to let it decide."""
    return code if supports_hint and code != AUTO else None
