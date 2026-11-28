# 03 · Engines and languages

> Prerequisites: [01 · How it works](01_How_It_Works.md) (what a segment is).

**The question:** Which engine should I pick, and does telling it my language make it faster?

**The short answer:** Use Parakeet V3 (the default) for English and 24 other European languages; it is the
fastest. Use faster-whisper for other languages such as Tamil or Hindi, and set the language, because
guessing it costs about 2.5 s per guess on this laptop.

## The picture

```mermaid
flowchart LR
    Q{"Which language?"} -->|"one of Parakeet's 25"| P["Parakeet V3 (default)"]
    Q -->|"Tamil, Hindi, ~75 more"| F["faster-whisper"]
    F -->|"set the language"| F2["skips the language guess"]
    Q -->|"need the old engine"| O["openai-whisper: optional, about 627 MB of libraries"]
    Q -->|"OK to upload audio"| A["OpenAI API: online, asks first"]
```

## Walk-through from first principles

### Engine and model

An **engine** is the program that runs speech recognition; a **model** is its learned knowledge, a large
file of numbers (the **weights**) produced by training on many hours of speech. The same engine can use
different models: a smaller model is faster and usually less accurate.

**int8 quantisation** stores each weight as an 8-bit number instead of a 32-bit one. The model becomes about
four times smaller and faster on a CPU; the accuracy cost for AUTT's use was not measured.

### The four engines

| Engine | Runs on | Languages | Default model | Notes |
|---|---|---|---|---|
| `parakeet` (default) | this PC | 25 European | Parakeet V3 int8, 670.6 MB, CC-BY-4.0 | ignores a language hint |
| `faster-whisper` | this PC | 100 | small int8, 486.2 MB, MIT | base (147.9 MB) is faster, less accurate |
| `openai-whisper` | this PC | 100 | small, 483.6 MB, MIT | optional: needs `uv sync --extra whisper-legacy` (PyTorch) |
| `openai-api` | OpenAI's servers | 100 | `whisper-1` | online, needs `OPENAI_API_KEY` and your confirmation |

`offline` is another name for `parakeet`, and `api` for `openai-api`
([engines/registry.py](../src/autt/engines/registry.py)). Sizes come from the catalog in
[models.py](../src/autt/models.py).

Parakeet's 25 languages ([languages.py](../src/autt/languages.py)): Bulgarian, Croatian, Czech, Danish, Dutch,
English, Estonian, Finnish, French, German, Greek, Hungarian, Italian, Latvian, Lithuanian, Maltese, Polish,
Portuguese, Romanian, Slovak, Slovenian, Spanish, Swedish, Russian, Ukrainian.

### Why the language hint matters for Whisper

A Whisper model works in two steps when it does not know the language: first it **detects** the language
from the audio, then it **transcribes**. Telling it the language (`--language ta`, or the Language menu)
skips the first step.

AUTT also helps when you leave it on **Auto**: after the first confident guess (probability ≥ 0.7) it reuses
that language for the rest of the recording ([engines/faster_whisper.py](../src/autt/engines/faster_whisper.py)).
So only the first sentence pays for detection.

Parakeet has no detection step. It accepts a language but ignores it (0.149 s vs 0.145 s, spike S3), so the
window disables the Language menu for Parakeet and says why.

### Which engine the app suggests

`languages.recommend(code)` returns Parakeet when Parakeet covers the language (it is the fastest), otherwise
faster-whisper. In the window ([gui/api.py](../src/autt/gui/api.py)), choosing a language the engine does not
cover is refused with "parakeet does not cover Tamil. Pick faster-whisper instead.", and switching to an engine
that does not cover the chosen language sets the language back to Auto and says so.

## An analogy

Engines are interpreters. Parakeet is very quick but speaks only European languages. Whisper speaks a hundred,
but when you walk in it first listens for a moment to work out which language you speak. Say "Tamil, please"
at the door and it starts at once.

Where it breaks: a human interpreter remembers the conversation. AUTT tells Whisper *not* to use the previous
sentence as context (`condition_on_previous_text=False`), so each sentence is handled on its own and one
mistake cannot spread into the next.

## Real numbers

**Measured 2026-11-29** on the development laptop with `uv run autt doctor --engine NAME --wav FILE`. Each line
is three separate runs. The time is the first transcription after loading, with language detection:

| Engine | Load | 2.5 s clip | 6.2 s clip |
|---|---|---|---|
| Parakeet V3 int8 | 1.8-3.2 s | 0.31-0.34 s | 0.42-0.43 s |
| faster-whisper small int8, Auto | 1.3-2.1 s | 4.97-5.32 s | 5.17-6.05 s |

**Language hint, measured 2026-11-29**, faster-whisper small, model loaded once, 3 calls each:

| Clip | Auto (detects every call) | `language="en"` |
|---|---|---|
| 2.5 s | 4.56-4.98 s | 2.31-2.71 s |
| 6.2 s | 4.83-5.24 s | 2.48-2.84 s |

So detection cost about 2.3-2.7 s per call here. Both engines wrote the same text:
"Please send me the report today." and "Hello team, I am testing the new transcription app and checking how
quickly the text appears."

**Earlier, 2026-11-28** (design spikes, same laptop, recorded in the
[design plan](../Agent/Plans/AUTT_v2_Design_and_Plan.md)): faster-whisper small 1.6 / 1.7 / 2.1 s and base
0.60 / 0.70 / 0.76 s on 2.5 / 6.2 / 14.2 s clips; Parakeet 0.21 / 0.45 / 0.86 s. The faster-whisper small
numbers re-measured on 2026-11-29 with `en` were slower (2.31-2.84 s). Treat every number as a range for this
laptop, not a promise.

What this means in the window (worked out from the numbers above; not measured in the window): with
faster-whisper small a transcription takes over 2 s, so grey previews refresh about every 2-3 s instead of
every second, because an older preview is dropped when a newer one is waiting. Parakeet keeps up with the
one-second rhythm.

## What can go wrong

- **Wrong engine for the language**: the window refuses the language and names the engine to pick, or sets
  the language back to Auto when you switch engines.
- **Auto guesses wrong on a short first sentence**: a guess under 0.7 probability is not reused, but a wrong
  confident one is. Set the language explicitly.
- **openai-whisper is "not installed on this PC"**: it needs PyTorch. The window shows the command
  `uv sync --extra whisper-legacy`. An in-app Install button is planned.
- **OpenAI API "unavailable"**: `OPENAI_API_KEY` is not set. See [07](07_Privacy_and_Offline.md).
- **openai-whisper speed**: not measured on 2026-11-29, because PyTorch is not installed on the laptop.

## Try it

Which engines cover a language, and which one AUTT recommends:

```powershell
uv run python -c "from autt import languages as L; [print(c, '->', L.language_name(c), '| engines:', ', '.join(L.engines_for(c)), '| recommend:', L.recommend(c)) for c in ('en', 'de', 'ta', 'hi')]"
```

```text
en -> English | engines: parakeet, faster-whisper, openai-whisper, openai-api | recommend: parakeet
de -> German | engines: parakeet, faster-whisper, openai-whisper, openai-api | recommend: parakeet
ta -> Tamil | engines: faster-whisper, openai-whisper, openai-api | recommend: faster-whisper
hi -> Hindi | engines: faster-whisper, openai-whisper, openai-api | recommend: faster-whisper
```

Time an engine on a test clip (needs its model downloaded):

```powershell
uv run autt doctor --engine parakeet --wav tests\data\short_2s.wav
```

```text
[OK] Engine parakeet: loaded in 1.9 s; transcribed 2.5 s of audio in 0.31 s
  Text: Please send me the report today.
```

(The command prints the full doctor report first; these are its last two lines.)

## Recap

- Parakeet V3 for English and 24 more European languages: fastest, and the default.
- faster-whisper for the other languages; naming the language saved about 2.5 s per call here.
- openai-whisper is an optional extra; the OpenAI API is the only online engine and always asks first.

**Explain it back:** Why does the Language menu do nothing useful for Parakeet but a lot for faster-whisper?

Next: [04 · Latency budget](04_Latency_Budget.md)
