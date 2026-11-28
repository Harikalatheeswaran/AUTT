# 00 · Start here

> Prerequisites: none. You need Windows and this repository. Every page explains its own terms.

**The question:** How does AUTT work, and in which order should I read about it?

**The short answer:** AUTT listens to a microphone or a speaker, cuts the sound into sentences, and turns each
sentence into text on your own computer. These pages explain each step from the ground up, with measured numbers.

## The picture

```mermaid
flowchart TD
    A["Microphone or speaker"] -->|"16,000 numbers per second"| B["Capture thread"]
    B -->|"32 ms frames"| C["Voice detector + segmenter"]
    C -->|"one sentence of audio"| D["Engine thread"]
    D -->|"grey draft, then final text"| E["Window or terminal"]
    D -.->|"only if you choose the online engine"| F["OpenAI API"]
```

Text version: sound → numbers → "is this speech?" → one sentence of audio → speech engine → text on screen.
The dotted arrow is the only path that can leave the computer, and it is off unless you choose it.

## Reading map

Each page answers one question. Read them in order the first time.

| Page | The question it answers |
|---|---|
| [01 · How it works](01_How_It_Works.md) | What happens between me speaking and the words appearing? |
| [02 · pywebview explained](02_pywebview_Explained.md) | How does a Python program get a web-page window, and how do the two talk? |
| [03 · Engines and languages](03_Engines_and_Languages.md) | Which engine should I pick, and does naming the language help? |
| [04 · Latency budget](04_Latency_Budget.md) | Why does text take about one second, and where does that second go? |
| [05 · Themes](05_Themes.md) | How does one click recolour the whole window, and is the text still readable? |
| [06 · Models and setup](06_Models_and_Setup.md) | What does `uv sync` install, and why are models not in Git? |
| [07 · Privacy and offline](07_Privacy_and_Offline.md) | How do I know my voice stays on my computer? |
| [08 · Troubleshooting](08_Troubleshooting.md) | Something is wrong. Where do I look first? |

## How every page is built

Every page follows the same nine steps, so you always know where to look:

```text
the question -> short answer -> picture -> walk-through -> analogy
-> real numbers -> what can go wrong -> try it -> recap
```

- **Real numbers** come from commands that were actually run. Each one names the machine and the date.
  Anything not measured says "not measured". Anything not built yet says "planned".
- **Try it** blocks are Windows PowerShell commands, run from the repository root (the folder with
  `pyproject.toml`). The output shown under them is what they printed when the page was written.

## Words used on every page

| Word | Meaning |
|---|---|
| **sample** | One measurement of air pressure, stored as a number. AUTT takes 16,000 per second. |
| **frame** | 512 samples in a row, which is 32 milliseconds of sound. |
| **VAD** | Voice activity detector: a small model that says how likely a frame is to be speech. |
| **segment** | The audio of one sentence, from where speech starts to where a pause ends it. |
| **engine** | The program that turns a segment into text (Parakeet, faster-whisper, ...). |
| **model** | The engine's learned knowledge: large files of numbers, downloaded once. |
| **partial** | Grey draft text for the sentence you are still speaking. It may change. |
| **final** | The locked text of a finished sentence. It does not change. |
| **thread** | A line of work inside one program. AUTT records on one and transcribes on another. |

The measurements in these pages were taken on the development laptop: Intel Core i7-11850H (8 cores,
16 threads), about 32 GB RAM, Windows 11, Python 3.14.2, CPU only. The design spikes ran on 2026-11-28; the
numbers re-measured for these pages are from 2026-11-29. Other computers will differ.

## What can go wrong when you start

- **The window does not open.** The window needs Microsoft Edge WebView2. AUTT prints the install command.
  `uv run autt --cli` works without it. See [08 · Troubleshooting](08_Troubleshooting.md).
- **Play stays disabled.** The selected engine has no model yet. Press **Download** in the window, or run
  `uv run autt setup`. See [06 · Models and setup](06_Models_and_Setup.md).

## Try it

`autt doctor` checks the whole setup without recording anything or going online:

```powershell
uv run autt doctor
```

Output on the development laptop (2026-11-29, exit code 0, 2.8 s):

```text
AUTT Doctor
Mode: OFFLINE
[OK] Python 3.14.2 (requires 3.12+)
[OK] Package: faster-whisper
[OK] Package: huggingface_hub
[OK] Package: numpy
[OK] Package: onnx-asr
[OK] Package: onnxruntime
[OK] Package: openai
[OK] Package: platformdirs
[OK] Package: pynput
[OK] Package: pywebview
[OK] Package: rich
[OK] Package: soundcard
[OK] WebView2 Runtime 158.0.4370.45
[OK] Windows microphone permission: allowed. Check Settings > Privacy & security > Microphone (ms-settings:privacy-microphone).
[OK] Audio devices detected: 2
  🔊 System speaker (Speakers (Realtek(R) Audio)) (default)
  🎙 Microphone Array (Intel® Smart Sound Technology for Digital Microphones) (default)
[OK] Model: parakeet-v3-int8
[OK] Model: faster-whisper-small
[MISSING] Model: faster-whisper-base
[MISSING] Model: openai-whisper-small
[OK] Model: openai-whisper-base
```

`[MISSING]` on a model you never chose is normal: unused models are optional.

## Recap

- AUTT turns sound into numbers, finds the sentences, and turns each sentence into text, all on this computer.
- Recording and transcribing run on separate threads, so a slow engine never makes the recording miss sound.
- Every number in these pages names its command, machine and date.

**Explain it back:** In one sentence each, what is the difference between a *frame*, a *segment* and a *model*?

Next: [01 · How it works](01_How_It_Works.md)
