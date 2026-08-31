# Concept & Problem Solving: How AUTT Converts Audio to Text

> This document explains, from first principles, how this project solves the problem
> **"Converting Audio to Text"**. It's written using the **Feynman technique**: explain
> it simply enough that you could teach it to someone else, using plain analogies
> before the technical detail. In short, it covers:
>
> - What the problem actually is, broken down into the smallest pieces
> - Which Python modules/tools were used for each piece, and *why* those specific tools
> - How the code is structured and how data flows through it
> - What you'd need to learn to build something like this yourself
>
> **Goal:** after reading this, you should be able to explain the whole system in your
> own words, and have a concrete starting point to build something similar yourself.

## Index

1. [Introduction](#1-introduction)
2. [The Problem Broken Down From First Principles](#2-the-problem-broken-down-from-first-principles)
3. [The Toolbox Python Modules We Used And Why](#3-the-toolbox-python-modules-we-used-and-why)
4. [How Digital Audio Actually Works](#4-how-digital-audio-actually-works)
5. [System Architecture And Data Flow](#5-system-architecture-and-data-flow)
6. [Concurrency How We Record While Listening For A Stop Key](#6-concurrency-how-we-record-while-listening-for-a-stop-key)
7. [Speech To Text How Whisper Turns Sound Into Words](#7-speech-to-text-how-whisper-turns-sound-into-words)
8. [Silence Detection And Live Streaming With Silero VAD](#8-silence-detection-and-live-streaming-with-silero-vad)
9. [Walking Through The Code File By File](#9-walking-through-the-code-file-by-file)
10. [Design Decisions And Trade Offs](#10-design-decisions-and-trade-offs)
11. [Testing Your Code Why Pytest Matters](#11-testing-your-code-why-pytest-matters)
12. [Concepts You Need To Build Something Like This Yourself](#12-concepts-you-need-to-build-something-like-this-yourself)
13. [A Suggested Learning Path](#13-a-suggested-learning-path)
14. [One Paragraph Summary Feynman Style](#14-one-paragraph-summary-feynman-style)

---

## 1. Introduction

Strip away all the code, and the problem is this:

> **A person speaks (or plays audio). We want the computer to write down what was said.**

That's it. Everything in this repository exists to answer four simple questions, in order:

1. **How do we capture sound into the computer?** (audio input)
2. **How do we know when to stop listening?** (control flow)
3. **How do we turn captured sound into written words?** (speech recognition)
4. **How do we show/save the result nicely?** (user interface & persistence)

Every module in `src/autt/` maps to one of these four questions. If you understand the
four questions, you understand the whole project — the rest is implementation detail.

```text
  "How do we get sound INTO the program?"        -> src/autt/audio.py
  "How do we know WHEN to stop?"                  -> src/autt/keyboard.py
  "How do we turn sound INTO text?"               -> src/autt/transcriber.py
  "How do we show/save results nicely?"           -> src/autt/ui.py + src/autt/main.py
```

---

## 2. The Problem Broken Down From First Principles

First-principles thinking means: don't start from "what libraries exist" — start from
"what is physically/logically true," and build up from there.

**Truth #1: Sound is a continuous physical wave (air pressure changing over time).**
Computers cannot store "continuous" anything — they store discrete numbers. So the very
first sub-problem is always: *how do we turn a continuous wave into a list of numbers a
computer can store?* This is called **sampling** (see [Section 4](#4-how-digital-audio-actually-works)).

**Truth #2: Recording has to start and stop at some point chosen by a human.**
That means the program needs to do two things "at the same time": keep recording audio,
*and* keep watching for the human to press a key. This is a **concurrency** problem —
solved with threads (see [Section 6](#6-concurrency-how-we-record-while-listening-for-a-stop-key)).

**Truth #3: "Understanding speech" is a pattern-recognition problem, not a rules problem.**
You cannot write an `if/else` chain that maps sound waves to words — human speech has
too much variation (accents, speed, noise, pitch). This requires a **statistical/machine
learning model** trained on huge amounts of speech, i.e. `openai-whisper`
(see [Section 7](#7-speech-to-text-how-whisper-turns-sound-into-words)).

**Truth #4: A CLI tool still needs to be a *good* user experience.**
Silently doing work with no feedback feels broken, even if it works. So we need visible
status (recording? stopped? transcribing?), clear errors, and a way to save results.

Put together, the problem decomposes into a pipeline:

```text
┌────────────┐   ┌──────────────┐    ┌───────────────┐    ┌───────────────┐     ┌───────────┐
│  1. INPUT  │──▶│ 2. DIGITIZE  │──▶│ 3. RECOGNIZE  │──▶│ 4. OUTPUT      │──▶│  5. SAVE   │
│  mic /     │   │  raw samples │    │  speech model │    │  Rich consol  │     │ transcript│
│  speaker   │   │  -> WAV file │    │  (Whisper /   │    │  panels       │     │ / audio   │
└────────────┘   └──────────────┘    │  OpenAI API)  │    └───────────────┘     └───────────┘
                                     └───────────────┘
```

Each box above is (almost) exactly one file in `src/autt/`. That is not an accident —
it's good software design: **one module, one responsibility.**

---

## 3. The Toolbox Python Modules We Used And Why

Think of each library as a tool bought specifically to solve one of the sub-problems
from [Section 2](#2-the-problem-broken-down-from-first-principles). None of them were picked because they're
"popular" — each solves a concrete need.

| Need | Module | What it actually gives us |
|---|---|---|
| Capture audio from mic/speakers | [`soundcard`](https://pypi.org/project/SoundCard/) | Cross-platform access to physical audio devices, including Windows **WASAPI loopback** (capturing "what you hear" from a speaker, not just a microphone) |
| Do math on raw audio samples | `numpy` | Audio samples are just arrays of numbers; numpy lets us convert, scale, and concatenate them fast, in bulk, without writing loops |
| Build a valid `.wav` audio file | `wave` (Python standard library) | Audio players/tools expect a specific byte layout (the WAV/RIFF format) — this module writes that layout for us, correctly, without us memorizing byte offsets |
| Detect a "stop" key press | [`pynput`](https://pypi.org/project/pynput/) | Listens to keyboard events **globally** (even if the terminal isn't focused), independent of the recording loop |
| Coordinate two things happening "at once" | `threading` (standard library) | Gives us a background thread for key-listening and a `threading.Event` — a thread-safe on/off flag — to signal "stop now" across threads |
| Turn speech into text (offline) | [`openai-whisper`](https://github.com/openai/whisper) | A pretrained neural network (see [Section 7](#7-speech-to-text-how-whisper-turns-sound-into-words)) that maps audio to text, runs entirely on your own CPU/GPU, no internet needed |
| Turn speech into text (cloud) | [`openai`](https://pypi.org/project/openai/) (Python SDK) | A thin HTTP client for calling OpenAI's hosted Whisper API instead of running the model locally |
| Decode audio for Whisper / export MP3 | `ffmpeg` (via [`imageio-ffmpeg`](https://pypi.org/project/imageio-ffmpeg/)) | Whisper itself requires the external `ffmpeg` program to decode audio; we bundle a copy via a small pip package so users don't need to install it separately |
| Detect speech vs. silence (trim / segment audio) | [`silero-vad`](https://github.com/snakers4/silero-vad) | A tiny pretrained neural network that labels which parts of audio are actually speech, so we can trim out silence and cut recordings into utterance-sized chunks (see [Section 8](#8-silence-detection-and-live-streaming-with-silero-vad)) |
| Nice terminal output | [`rich`](https://rich.readthedocs.io/) | Gives us colored panels, styled text, and layout primitives instead of hand-rolling ANSI escape codes |
| Parse command-line flags (`--engine`, `--max-seconds`, ...) | `argparse` (standard library) | Turns `--stop-key q` typed by a user into a clean Python object (`args.stop_key`) |
| Temp files & cleanup | `tempfile`, `pathlib`, `contextlib` (standard library) | Safe, cross-platform ways to create scratch files and guarantee cleanup even when errors happen |
| Lightweight structured data | `dataclasses` (standard library) | `AudioDeviceOption` is just "a few fields bundled together" — a dataclass avoids writing a full class with `__init__` boilerplate |

**The pattern to notice:** almost every *hard* problem (real device access, WASAPI
loopback, neural speech recognition, audio file formats) is delegated to a specialized
library that already solved it well. Our own code is mostly **glue**: wiring these
tools together in the right order, with good error handling and a friendly interface.
This is normal, professional software engineering — you rarely reinvent low-level wheels.

---

## 4. How Digital Audio Actually Works

You don't need a sound-engineering degree, but you do need these four ideas:

**Sampling rate** — how many numbers per second we record. Human speech is understandable
at 16,000 samples/second (16 kHz); music/system audio in this project is captured at
48,000/second (48 kHz) for higher fidelity. More samples/second = more accurate but bigger.

**Bit depth / sample format** — how big each number is. We use 16-bit integers
(`int16`, range -32768 to 32767) for saved files, and 32-bit floats (`float32`, range -1.0
to 1.0) while doing the actual capture (that's the format `soundcard` naturally gives us).

**Channels** — 1 channel = mono (one number per sample), 2 channels = stereo (two numbers,
one per ear). Microphones in this project are recorded as mono; system-speaker loopback
is recorded as stereo (matching how it's actually played back).

### Zooming In: What Exactly Are PCM And WAV

The words "PCM" and "WAV" get thrown around a lot, so let's build them up from scratch,
one step at a time.

**Step 1 — Sound is a wave.** When you speak, your voice vibrates the air into a smooth,
continuous wave:

```text
   /\      /\       /\
  /  \    /  \     /  \
 /    \  /    \   /    \
---------------------------------> Time
```

This is called an **analog signal** — smooth and continuous. Computers can't store
"smooth" directly; they only understand discrete numbers.

**Step 2 — A computer takes snapshots of the wave.** Many times per second, it measures
how "high" the wave is at that instant:

```text
Wave height at different moments:

Time 1 -> 100
Time 2 -> 120
Time 3 -> 150
Time 4 -> 130
Time 5 -> 90
```

The wave becomes a sequence of numbers — `100, 120, 150, 130, 90, ...` — called
**samples**. This process is called **Analog-to-Digital Conversion (ADC)**, and how many
snapshots are taken per second is exactly the **sampling rate** described above.

**Step 3 — PCM is simply "raw samples, with no compression."** PCM stands for **Pulse
Code Modulation**, but despite the fancy name it just means: *the actual sample numbers,
stored as-is.* No MP3-style compression, no encoding tricks — just pure values, one
after another:

```text
Sample #1 = 1250
Sample #2 = 1301
Sample #3 = 1200
Sample #4 = 1190
```

That's it. That *is* PCM audio — a book containing only numbers, where each number
represents the speaker/microphone position at one particular instant.

**Step 4 — WAV is not really "an audio format," it's a container.** A common
misconception is that WAV *is* the audio. In reality:

```text
PCM = the water
WAV = the bottle
```

The water (the actual sound data) doesn't change depending on which bottle holds it.
The WAV "bottle" just adds a label describing what's inside — sample rate, bit depth,
number of channels — followed by the raw PCM data itself:

```text
+---------------------+
| WAV Header          |
+---------------------+
| PCM Audio Samples   |
+---------------------+
```

**Step 5 — Why the header matters.** Without it, a media player looking at
`1200, 1300, 1250, ...` has no way to know: Is this 8-bit or 16-bit? Mono or stereo?
Sampled at 8kHz or 44.1kHz? The WAV header answers exactly those questions up front, e.g.
`Sample Rate = 16000 Hz`, `Bit Depth = 16-bit`, `Channels = 1 (Mono)` — so every audio
player/tool can correctly interpret the raw numbers that follow.

**Step 6 — Converting PCM to WAV barely changes anything.** Suppose you have raw PCM
samples `100, 120, 150, 130, 90`. Converting to WAV means:

```text
BEFORE (PCM only)              AFTER (WAV)
----------------------         ----------------------------------
100                            [WAV HEADER]
120                            Sample Rate = 16000
150                            Channels    = 1
130                            Bit Depth   = 16
90                             [PCM DATA]
                               100, 120, 150, 130, 90
```

Notice: **the sample numbers themselves never changed** — a header was simply added in
front of them. "Converting PCM to WAV" almost always means *wrapping* PCM data inside a
WAV container, not transforming the actual sound.

**Step 7 — Streaming in packets.** Audio captured live often arrives in small chunks —
exactly what happens in `record_audio()` in this project, chunk by chunk from
`recorder.record(numframes=blocksize)`:

```text
Packet 1: PCM samples 1-160
Packet 2: PCM samples 161-320
Packet 3: PCM samples 321-480
        │
        ▼  (once recording stops)
Concatenate all packets together
        │
        ▼
Add a WAV header in front
        │
        ▼
   final .wav file
```

**One-line summary:** *PCM is the raw numerical representation of sound; WAV is a file
container that adds a header describing how to interpret that PCM data.* Or, as a tiny
analogy:

```text
PCM = a letter
WAV = an envelope + that same letter
```

The message (the audio) never changes — only whether it's wrapped in an envelope that
tells everyone else how to read it.

Here's exactly how this maps onto the byte layout used by this project:

```text
 WAV FILE BYTE LAYOUT (RIFF container)
 ┌─────────────────────────────────────────────┐
 │ "RIFF" + file size + "WAVE"                 │  <- container header
 ├─────────────────────────────────────────────┤
 │ "fmt " chunk: sample rate, channels,        │  <- describes HOW to read
 │              bits per sample, etc.          │     the data that follows
 ├─────────────────────────────────────────────┤
 │ "data" chunk: the actual raw PCM samples    │  <- the numbers themselves
 │  [sample][sample][sample][sample]...        │
 └─────────────────────────────────────────────┘
```

In code, this is exactly what `_wav_from_pcm()` in `src/autt/audio.py` builds, using the
standard-library `wave` module so we never have to hand-write that header:

```python
def _wav_from_pcm(pcm_bytes: bytes, sample_rate: int, channels: int) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wave_file:
        wave_file.setnchannels(channels)
        wave_file.setsampwidth(2)       # 2 bytes = 16-bit samples
        wave_file.setframerate(sample_rate)
        wave_file.writeframes(pcm_bytes)
    return buffer.getvalue()
```

And this is the conversion from what `soundcard` gives us (floats -1.0..1.0) to what a
WAV file needs (16-bit integer PCM), in `record_audio()`:

```python
pcm_float = np.concatenate(frames, axis=0)                       # join all captured chunks
pcm_int16 = np.clip(pcm_float * 32767.0, -32768, 32767).astype(np.int16).tobytes()
```

That one line is the entire bridge between "physics" (captured sound) and "a file
format everything else understands."

---

## 5. System Architecture And Data Flow

Here's the full journey of one recording session, top to bottom:

```text
┌────────────────────────────────────────────────────────────────────────────────┐
│                                    main.py                                     │
│                     (orchestrates everything below, in order)                  │
└────────────────────────────────────────────────────────────────────────────────┘
        │
        │ 1. list_audio_devices() ─────────────────────────────► audio.py
        │    "what mics/speakers are currently active?"
        ▼
┌───────────────────┐
│ user picks a      │   (or --source flag skips this prompt)
│ source from menu  │
└───────────────────┘
        │
        │ 2. create_stop_listener() ───────────────────────────► keyboard.py
        │    starts a background thread watching for the stop key
        ▼
┌───────────────────┐
│ countdown (3s)    │
└───────────────────┘
        │
        │ 3. record_audio(stop_event, max_seconds) ─────────────► audio.py
        │    blocks, capturing audio in small chunks, until
        │    stop_event is set OR max_seconds elapses
        ▼
┌───────────────────┐
│ wav_bytes in RAM  │──► also staged to Audio/*.wav.tmp (crash safety net)
└───────────────────┘
        │
        │ 4. Transcriber(engine, model).transcribe(wav_bytes) ──► transcriber.py
        │    "offline" -> openai-whisper (local model, needs ffmpeg)
        │    "api"     -> OpenAI hosted Whisper endpoint (needs internet + API key)
        ▼
┌───────────────────┐
│  transcript text  │
└───────────────────┘
        │
        │ 5. render as Rich panels ──────────────────────────────► ui.py
        ▼
┌─────────────────────┐
│ prompts: save       │
│ transcript? (.txt)  │
│ save audio? (.mp3)  │
└─────────────────────┘
```

**Module dependency graph** (who imports/calls whom):

```text
                      ┌───────────┐
                      │  main.py  │  (the conductor)
                      └─────┬─────┘
        ┌───────────────────┼────────────────────┬───────────────┐
        ▼                   ▼                    ▼               ▼
  ┌───────────┐      ┌─────────────┐      ┌──────────────┐  ┌──────────┐
  │ audio.py  │      │ keyboard.py │      │transcriber.py│  │  ui.py   │
  │ (capture) │      │ (stop key)  │      │ (speech->txt)│  │ (display)│
  └───────────┘      └─────────────┘      └──────┬───────┘  └──────────┘
                                                  │
                                                  ▼
                                       ┌─────────────────────┐
                                       │ ffmpeg_support.py   │
                                       │ (ensures ffmpeg     │
                                       │  is available)      │
                                       └─────────────────────┘
```

Notice `main.py` never talks to `soundcard`, `whisper`, or `pynput` **directly** — it
always goes through our own modules (`audio.py`, `transcriber.py`, `keyboard.py`). This
is an important design idea called **encapsulation**: `main.py` doesn't need to know
*how* recording works, only that `record_audio(...)` returns `(wav_bytes, duration)`. If
we ever swapped `soundcard` for a different audio library, only `audio.py` would change.

---

## 6. Concurrency How We Record While Listening For A Stop Key

Here's the core tension: while `record_audio()` is busy capturing sound in a loop, how
does it also "notice" that the user pressed Esc? A single thread can't do two blocking
things simultaneously. The solution is a **second thread** plus a **shared flag**:

```text
   MAIN THREAD                              KEYBOARD LISTENER THREAD
   (recording loop)                         (pynput, runs in background)

   stop_event = threading.Event()  ───────► shares the SAME Event object
        │
        ▼
   while not stop_event.is_set()                       │
       and time < max_seconds:                         │
          capture next audio chunk                     │
          (blocks ~50ms per chunk)                     │
                                                       ▼
                                          user presses "Esc" key
                                                       │
                                                       ▼
                                          on_press() callback fires
                                                       │
                                                       ▼
                                          stop_event.set()   <── flips the flag
        │
        ▼
   next loop check sees is_set() == True
   loop exits, recording stops
```

Why a `threading.Event` and not, say, a plain boolean variable? Because ordinary
variables aren't guaranteed to be safely visible across threads without extra care
(a subtle bug class called a **race condition**). `threading.Event` is specifically
designed by the Python standard library to be a safe, simple "flag" that one thread can
set and another can check/wait on — exactly the tool for this job.

In the code (`src/autt/keyboard.py`):

```python
def create_stop_listener(stop_key: str, stop_event: threading.Event) -> keyboard.Listener:
    def on_press(key):
        if key matches stop_key:
            stop_event.set()          # <- the only thing the listener thread does
    listener = keyboard.Listener(on_press=on_press)
    listener.daemon = True            # dies automatically when the program exits
    return listener
```

And the consumer side (`src/autt/audio.py`):

```python
while not stop_event.is_set() and (time.monotonic() - start_time) < max_seconds:
    frames.append(recorder.record(numframes=blocksize))
```

Two independent stopping conditions are checked every loop: **the user's choice**
(`stop_event`) and **the safety limit** (`max_seconds`, default 360s) — whichever
happens first wins. That's the entire concurrency model of this app: one flag, checked
from two different threads.

---

## 7. Speech To Text How Whisper Turns Sound Into Words

You don't need to know deep learning to use Whisper, but understanding the shape of the
pipeline demystifies it completely — it's not "magic," it's a sequence of transformations:

```text
  raw audio samples (numbers over time)
            │
            ▼
  ┌───────────────────────┐
  │  Mel Spectrogram      │   turns "sound over time" into "which frequencies
  │  (a kind of picture)  │   are present, at each moment" — literally an image
  └───────────┬───────────┘   (like a heat-map of pitch vs. time)
              ▼
  ┌───────────────────────┐
  │  Encoder (transformer)│   a neural network that reads the whole "picture" and
  │                       │   builds an internal numeric summary of the sounds
  └───────────┬───────────┘
              ▼
  ┌───────────────────────┐
  │  Decoder (transformer)│   generates text one word-piece ("token") at a time,
  │                       │   using the encoder's summary + everything written so far
  └───────────┬───────────┘
              ▼
        "hello world"
```

This "encoder -> decoder" shape is the same general idea used by translation tools
(e.g. translating English text to French): one half *understands* the input, the other
half *generates* the output, token by token. Whisper was trained on hundreds of
thousands of hours of real speech paired with its correct transcript, so it has learned
statistically which sounds correspond to which words, across many accents/languages.

**Why does Whisper need `ffmpeg`?** Because step 1 (turning raw audio into a mel
spectrogram) requires decoding whatever audio format is given into a consistent raw
sample stream first — Whisper's own code shells out to the `ffmpeg` command-line tool
to do that decoding, regardless of what audio library *we* used to record it. That's why
`src/autt/ffmpeg_support.py` exists: to guarantee `ffmpeg` is available (see
[Section 10](#10-design-decisions-and-trade-offs)).

**Two ways this project uses Whisper** (see `src/autt/transcriber.py`):

- `--engine offline`: downloads a Whisper model once, then runs it on your own machine
  (`whisper.load_model(...)` + `model.transcribe(path)`). No internet needed after the
  first download; slower on CPU-only machines, especially for larger models.
- `--engine api`: sends the audio to OpenAI's hosted servers, which run a (usually
  larger, faster) Whisper model for you, and returns text over HTTPS. Requires an
  internet connection and an `OPENAI_API_KEY`.

Both paths return the exact same thing to the rest of the program: a plain Python
`str`. That's a deliberate design choice — the rest of the program never needs to know
which engine produced the text.

---

## 8. Silence Detection And Live Streaming With Silero VAD

Once we could capture sound and turn it into text, two real-world annoyances remained:

1. **People pause.** A 60-second recording might be **20 seconds of talking and 40
   seconds of silence** — yet we were feeding *all* of it to Whisper, wasting time and CPU.
2. **Batch feel.** The old flow was "record everything → stop → wait → get all the text
   at once." It works, but it feels slow: you get nothing until the very end.

Both problems have the same root need: **the program has to know which moments contain
speech and which are silence.** That capability is called **Voice Activity Detection
(VAD)**.

### What is VAD, in plain words?

Imagine a friend with their finger on a "record" button who only presses it while you're
actually talking, and lets go the instant you go quiet. VAD is that friend, automated:
given a stream of audio, it answers one question over and over — *"is someone speaking
right now, yes or no?"*

You **cannot** do this reliably with a simple "is it loud?" rule, because background hum,
keyboard clicks, and breaths are also "loud-ish," while quiet speech is "soft-ish."

- Telling speech apart from non-speech is a **pattern-recognition** problem — the same kind
  of problem as recognizing words (see [Section 7](#7-speech-to-text-how-whisper-turns-sound-into-words)),
  just much smaller.

### What is Silero VAD specifically?

[**Silero VAD**](https://github.com/snakers4/silero-vad) is a tiny pretrained neural
network whose *only* job is that yes/no speech question. It's the perfect tool here
because it is:

- **Small & fast** — a few megabytes; it runs in real time on a plain CPU, unlike the
  much larger Whisper model.
- **Robust** — trained on lots of real-world noisy audio, so it beats naive
  loudness/energy thresholds.
- **Simple to use** — you feed it small fixed-size chunks of 16 kHz audio and it tells
  you where speech starts and ends.

Think of it as a **bouncer at a door**: it doesn't care *what* you say (that's Whisper's
job), only *whether* you're speaking at all — and it only lets the "speech" moments
through to the expensive transcription step.

### The one rule Silero has: 16 kHz, 512-sample windows

Silero was trained to look at audio in fixed little windows: exactly **512 samples at a
time**, at a **16,000 Hz** sample rate (about 32 milliseconds of sound per window).

- Our microphone records at 48,000 Hz, so before handing audio to Silero we **downsample** it
  to 16 kHz (roughly, keep 1 sample out of every 3).
- Important: we only downsample the *copy we show Silero for detection* — the actual audio
  we keep and transcribe stays at full quality.
- Silero is just the bouncer; it doesn't need hi-fi to decide "speech or not."

### Where the logic lives

| File | Role |
|---|---|
| `src/autt/vad.py` | **Batch** silence-trimming: takes a finished recording and returns a copy with the silent stretches cut out. |
| `src/autt/streaming.py` | **Live** segmentation: uses the *same* VAD, but on audio as it arrives, to cut it into utterance-sized chunks and transcribe each one immediately. |

Two files, one idea, two timings: `vad.py` runs **after** recording; `streaming.py` runs
**during** recording.

### How batch silence-trimming works (`vad.py`)

This is the default path (you can turn it off with `--no-vad`). After you stop recording,
before transcription:

```text
  full recording (with pauses)
            │
            ▼
  make a 16 kHz mono COPY  ──────► Silero VAD
            │                          │
            │                 "speech is at 0.0-2.1s,
            │                  and 5.4-9.8s" (timestamps)
            ▼                          │
  slice those time ranges out ◄────────┘
  of the ORIGINAL full-quality audio
            │
            ▼
  shorter recording = speech only  ──► Whisper (faster, cheaper)
```

The key trick:

- Silero reports **time ranges** ("speech happened from second 5.4 to 9.8").
- We then cut those exact ranges out of the *original* audio and glue them together,
  throwing away everything in between.
- Whisper then only sees speech, so it finishes faster and never wastes effort
  "transcribing" silence.
- If Silero finds *no* speech at all, we play it safe and keep the original audio untouched
  (better to transcribe too much than to accidentally delete everything).

### How live streaming works (`streaming.py`, `--stream`)

Streaming reuses the same bouncer, but instead of waiting for the whole recording it
feeds Silero the audio *as it's captured*, using Silero's streaming helper
(`VADIterator`) which emits two kinds of events: **"speech just started"** and **"speech
just ended."**

```text
  PRODUCER THREAD                 MAIN THREAD (segment + transcribe)
  ───────────────                 ─────────────────────────────────
  mic records 50ms                pull block from queue
  blocks, drops them   ──queue──► resample to 16kHz, feed Silero 512 at a time
  onto a queue                         │
                                       ├─ "speech started" → begin collecting a chunk
                                       │
                                       ├─ (keep collecting blocks into the chunk)
                                       │
                                       └─ "speech ended"  → send THAT chunk to Whisper,
                                                            append its text to the live
                                                            transcript on screen
```

So every time you finish a sentence and pause, that single utterance is transcribed and
appears on screen — you don't wait for the whole session to end. This is why it *feels*
much closer to live captioning than the batch flow.

Two design details worth calling out (both mirror patterns from earlier sections):

- **A background "producer" thread keeps capturing while the main thread transcribes.**
  Whisper is slow, so if we transcribed on the *same* thread that reads the microphone,
  we'd drop audio during transcription. Instead the producer thread just shovels raw
  audio blocks onto a `queue.Queue` (a thread-safe conveyor belt), and the main thread
  takes its time segmenting and transcribing — no audio is lost. This is the same
  "two threads + a shared safe handoff" idea as the stop-key concurrency in
  [Section 6](#6-concurrency-how-we-record-while-listening-for-a-stop-key), just with a
  queue instead of an `Event`.
- **Transcription happens on the main thread, not a third thread.** Because each finished
  utterance is transcribed one at a time on a single thread, the transcript stays in the
  right order and the on-screen live panel updates safely without any locking headaches.

### Why this matters (the payoff)

| Without VAD | With VAD |
|---|---|
| Whisper processes silence too (wasted CPU/time) | Whisper only sees speech (faster, cheaper) |
| Chunk boundaries are arbitrary | Chunks break at natural pauses between sentences |
| Text appears only at the very end | Text appears after each utterance (`--stream`) |

In short: **Silero VAD is a tiny, fast "is this speech?" detector**, and AUTT uses it in
two files — `vad.py` to trim silence out of finished recordings, and `streaming.py` to
cut live audio into sentence-sized pieces so transcription can happen as you speak.

---

## 9. Walking Through The Code File By File

### `src/autt/audio.py` — capturing sound

Two public functions matter most:

- `list_audio_devices()` — asks the OS (via `soundcard`) which speakers/microphones are
  *currently* active, and returns a list of `AudioDeviceOption` (a `dataclass` — a
  labeled bundle of `label`, `icon`, `kind`, `device_id`, `channels`, `sample_rate`).
  Speaker entries are obtained by asking for **loopback** microphones
  (`sc.all_microphones(include_loopback=True)`) — a "loopback microphone" is really a
  virtual capture point that receives whatever a speaker is currently playing, which is
  how "record what you hear" works.
- `record_audio(stop_event, max_seconds, ...)` — opens the chosen device, loops reading
  small chunks (`recorder.record(numframes=blocksize)`) into a list, stops on the
  `stop_event` or the timeout, converts the collected `float32` samples into 16-bit PCM,
  and wraps them into a valid WAV file (`_wav_from_pcm`). Returns `(wav_bytes, duration)`.

### `src/autt/keyboard.py` — knowing when to stop

A tiny, single-purpose module: `create_stop_listener(stop_key, stop_event)` builds a
`pynput.keyboard.Listener` whose only job is calling `stop_event.set()` when the
configured key is pressed. See [Section 6](#6-concurrency-how-we-record-while-listening-for-a-stop-key) for why.

### `src/autt/transcriber.py` — turning sound into words

The `Transcriber` class hides *which* engine is used behind one method: `transcribe(wav_bytes) -> str`.
Callers (`main.py`) never need an `if engine == "offline"` check themselves — that's
encapsulated here. Key details:

- Caches the loaded Whisper model (`self._loaded_model`) so it's only loaded once per
  run, not once per call (model loading is the slowest part).
- Wraps temp-file creation/cleanup in a small `contextlib.contextmanager`
  (`_temp_wav_file`) so every code path — success *or* exception — still deletes the
  scratch file. This "guaranteed cleanup regardless of errors" pattern is one of the most
  useful things a context manager (`with ...:`) gives you.
- Calls `ensure_ffmpeg_on_path()` before attempting offline transcription, and raises a
  clear, actionable `TranscriptionError` if ffmpeg truly can't be found anywhere.

### `src/autt/ffmpeg_support.py` — a support utility, not core logic

`ensure_ffmpeg_on_path()` embodies a simple idea: *"first check if the tool we need
already exists; only then fall back to providing our own copy."* It checks
`shutil.which("ffmpeg")` first (system-installed ffmpeg wins if present), and otherwise
copies a bundled static binary (from the `imageio-ffmpeg` pip package) into a cache
folder and prepends that folder to the `PATH` environment variable for this process —
so any subprocess launched afterwards (including inside Whisper) can find `ffmpeg` by
name, automatically.

### `src/autt/vad.py` — telling speech from silence

Holds the **batch** silence-trimming logic (see [Section 8](#8-silence-detection-and-live-streaming-with-silero-vad)).
`trim_silence(wav_bytes)` makes a 16 kHz mono copy of the recording, asks **Silero VAD**
where speech occurs, and returns a new WAV containing only those speech ranges cut from
the *original* full-quality audio. It's best-effort by design: if the VAD dependency or
model isn't available it raises `VADError` (and `main.py` simply falls back to the full
recording), and if no speech is detected it returns the audio unchanged so nothing is
ever lost.

### `src/autt/streaming.py` — transcribe as you speak

The **live** (`--stream`) counterpart. `stream_transcribe(...)` runs a background
producer thread that pushes 50 ms audio blocks onto a `queue.Queue`, while the main
thread feeds those blocks through Silero's streaming `VADIterator`, cuts the audio at
each speech start/end boundary, and transcribes each finished utterance immediately —
appending the text to a live-updating Rich panel. See
[Section 8](#8-silence-detection-and-live-streaming-with-silero-vad) for the full
walkthrough of why it's structured this way.

### `src/autt/ui.py` — talking to the human

Thin wrappers around `rich` building blocks (`Panel`, `Text`, `Console`). Each function
(`status_panel`, `transcript_panel`, `error_panel`, `render_instructions`) takes plain
data in and returns a `rich.panel.Panel` — none of them print anything themselves. This
separation ("build the thing to display" vs. "actually display it") makes the UI code
trivially testable and reusable.

### `src/autt/main.py` — the conductor

This is the only file that knows the **order** of operations: parse args → pick a
device → countdown → record (optionally VAD-trimming silence, or `--stream` for live
utterance-by-utterance transcription) → stage a temp copy → transcribe → display → offer
to save transcript/audio → clean up. It calls into every other module but contains almost
no low-level logic itself — it *orchestrates*. This is a very common and useful shape for
a program's entrypoint: keep it thin, push real logic down into focused modules.

---

## 10. Design Decisions And Trade Offs

Real engineering is full of "it depends" decisions. A few worth understanding:

**Why `soundcard` instead of the more famous `sounddevice`?**
Both wrap the same underlying native audio libraries. But recording *system audio*
("what you hear") on Windows requires **WASAPI loopback mode**, and `soundcard` exposes
that cleanly (`get_microphone(..., include_loopback=True)`), while `sounddevice`
does not expose an equivalent flag at all — an early implementation attempt using
`sounddevice` crashed outright. Lesson: verify a library actually supports your specific
requirement, don't assume from its popularity.

**Why keep the audio in memory (`wav_bytes`) instead of only ever writing to disk?**
Passing bytes directly between functions is simpler and faster than repeatedly reading
files from disk — but we *also* write a temporary safety-net copy to `Audio/*.wav.tmp`
in case the process crashes mid-transcription, and delete it automatically unless the
user explicitly chooses to keep it. This is a trade-off between simplicity/speed
(memory) and durability (disk), and we get a bit of both.

**Why a hand-rolled `AudioError` / `TranscriptionError` / `KeyboardStopError` per
module instead of one generic exception?**
Specific exception types let calling code (`main.py`) catch failures precisely and show
a clean error panel, instead of leaking a scary raw stack trace to the terminal. It also
documents, just by reading a function's `try/except`, exactly what can go wrong.

**Why does every generic `except Exception as exc:` re-raise as
`SomeError(f"... {exc}") from exc` instead of a bare message?**
Early in this project a bug was hidden by a bare generic message ("Offline transcription
failed.") which hid the real cause (`ffmpeg` missing). Always surfacing `{exc}` — the
real underlying error text — makes debugging dramatically faster, while `from exc`
preserves the full traceback chain for anyone who needs to dig deeper.

**Why auto-provision `ffmpeg` via `imageio-ffmpeg` instead of just telling users to
install it themselves?**
Fewer manual setup steps = fewer people giving up before they even try the tool. We did
reject one candidate package (`static-ffmpeg`) after noticing it silently pulled in ~19
unrelated packages (including packaging/publishing tools like `twine`) — a red flag for
supply-chain bloat/risk. `imageio-ffmpeg` only adds itself. Lesson: always check what a
new dependency actually brings with it before adopting it.

---

## 11. Testing Your Code Why Pytest Matters

### Why bother testing at all

Here's the first-principles question: **how do you know your code works?** You could
run the program by hand and look at the output — but that only proves it worked once,
today, on your machine. A week later you change one function, and something else, far
away in the codebase, silently breaks. You won't notice until a user hits the bug.

An analogy: imagine a school where the only way to check if students understood a topic
was to never give exams — just assume they learned it because you taught it once. That
obviously doesn't work. Tests are exams for your code — small, repeatable checks that
prove a specific piece of behavior still works, every single time you run them, in
seconds.

Automated tests give you three concrete things:

- **A safety net.** Change code confidently, because if you break something, a test
  fails immediately — instead of a user finding out for you, later, in production.
- **Living documentation.** A test named `test_has_max_time_elapsed_true` tells you
  exactly what that function is supposed to do, better than a comment ever could,
  because it's proven, not just claimed.
- **A design pressure toward simpler code.** Code that's hard to test is very often
  poorly structured code (see below) — writing tests early tends to push you toward
  cleaner designs.

### What pytest actually is

[pytest](https://docs.pytest.org/) is a Python library that:

1. **Discovers** test code automatically (any file named `test_*.py` or `*_test.py`,
   and inside it, any function named `test_*`).
2. **Runs** each of those functions.
3. **Reports** which ones passed and which ones failed, and why, showing you exactly
   which value was wrong.

That's the entire concept. You don't need a special "test language" — a pytest test is
just a normal Python function that uses the plain `assert` keyword to state "this should
be true." If the `assert` is true, the test passes silently. If it's false, pytest shows
you exactly what was expected vs. what actually happened.

```text
 PYTEST TEST-RUN FLOW
 ┌──────────────────────────┐
 │ 1. You run: pytest       │
 └────────────┬─────────────┘
              ▼
 ┌────────────────────────────────────────────┐
 │ 2. DISCOVERY                               │
 │    scan for files named test_*.py          │
 │    scan inside them for def test_*(): ...  │
 └────────────┬───────────────────────────────┘
              ▼
 ┌────────────────────────────────────────────┐
 │ 3. RUN each test function, one by one      │
 │    each one is 100% independent            │
 └────────────┬───────────────────────────────┘
              ▼
 ┌────────────────────────────────────────────┐
 │ 4. REPORT                                  │
 │    .  = passed     F = failed              │
 │    shows a diff for every failure          │
 └────────────────────────────────────────────┘
```

### The anatomy of one test: Arrange, Act, Assert

Almost every good test, in any language, follows the same three-step shape:

```text
 ARRANGE  -> set up the inputs / starting state
 ACT      -> call the function you're actually testing
 ASSERT   -> check the result is what you expected
```

Here's the smallest possible real example, completely outside this project, to show the
idea in isolation:

```python
# a plain function, in say calculator.py
def add(a, b):
    return a + b

# a test for it, in test_calculator.py
def test_add():
    result = add(2, 3)     # ARRANGE (inputs 2, 3) + ACT (call add)
    assert result == 5     # ASSERT (check the outcome)
```

Save both files in the same folder and run `pytest` — no configuration needed. Pytest
finds `test_calculator.py` because of its `test_` prefix, finds `test_add()` inside it
for the same reason, runs it, and reports one passing test. Change `add()` to
(accidentally) return `a - b`, run pytest again, and it fails loudly with a clear
message showing the expected `5` didn't match the actual `-1` — that's the safety net in
action.

### Why some functions are easy to test and others aren't

This is one of the most useful lessons testing teaches you about software design.
Compare two kinds of functions:

- **Pure logic functions** — the same input always gives the same output, and they
  don't touch the microphone, network, disk, or clock. Example from this project:
  `has_max_time_elapsed(start_time, max_seconds, current_time)` in `src/autt/audio.py`
  — given the same three numbers, it always returns the same True/False. Trivial to
  test, no hardware or mocking required.
- **I/O / hardware-bound functions** — their result depends on the outside world (a
  real microphone, a real neural network, the real current time, a real file on disk).
  Example: `record_audio()` needs an actual audio device; `Transcriber.transcribe()`
  needs an actual (large, slow) model. These are possible to test, but need extra tools
  (fake/"mock" microphones, recorded sample files, etc.) that add complexity.

The practical lesson used throughout this project: whenever possible, separate the pure
logic part of a function from its talks-to-the-real-world part, so the logic can be
tested directly, quickly, and without any special hardware — exactly what makes
`has_max_time_elapsed` and `format_save_filename` easy, focused, one-line-assert tests.

### How this project actually uses pytest

The whole test suite lives in one file, `tests/test_autt.py`. It has four tests:

- `test_format_save_filename` — does a fixed timestamp always produce the exact
  expected filename string? (No file is actually written — this only tests the naming
  logic, not disk I/O.)
- `test_has_max_time_elapsed_false` and `test_has_max_time_elapsed_true` — given fake,
  fixed "clock" values (`current_time=...`), does the timeout math come out right, both
  just-under and exactly-at the limit? This is why that function accepts an optional
  `current_time` parameter in the first place — it lets tests supply a fake clock
  instead of depending on the real one, which would make the test slow and
  non-repeatable.
- `test_stop_event_can_be_set` — confirms the basic on/off behavior of the
  `threading.Event` flag used for the concurrency pattern in
  [Section 6](#6-concurrency-how-we-record-while-listening-for-a-stop-key), without
  needing a real keyboard or microphone at all.

Notice the pattern: every one of these tests targets a pure, deterministic piece of
behavior. Deliberately **not** tested directly: `record_audio()`,
`Transcriber.transcribe()`, and the interactive prompts in `main.py`. Those all need a
real microphone, a real multi-hundred-MB model, or a live terminal — trying to
unit-test them directly would mean the test suite needs special hardware/mocking just to
run at all, which defeats the point of tests being fast and runnable by anyone,
anywhere, in seconds. This is a normal, deliberate trade-off in real-world testing: test
what you can test cheaply and reliably; verify the rest by hand or with slower, separate
integration tests.

### Running the tests in this project

```bash
uv sync --extra test   # installs pytest (a dev-only tool, not needed to run AUTT itself)
uv run pytest -q       # discovers tests/test_autt.py, runs it, reports pass/fail
```

That's also exactly why `pytest` lives under `[project.optional-dependencies]` in
`pyproject.toml` rather than the main `dependencies` list — someone just using the
`autt` CLI never needs pytest installed at all; only contributors running or writing
tests do.

---

## 12. Concepts You Need To Build Something Like This Yourself

If you want to build a project like this from scratch on your own, here is the concept
checklist, roughly in the order you'd naturally learn them:

1. **Python fundamentals** — functions, classes, exceptions, `with` statements (context
   managers), type hints. Everything else builds on this.
2. **Reading/writing files & bytes** — the difference between text and binary data,
   `pathlib.Path`, and why audio is handled as `bytes` rather than `str`.
3. **What digital audio is** — sampling rate, bit depth, channels, PCM, and container
   formats like WAV (see [Section 4](#4-how-digital-audio-actually-works)). You don't need to derive the
   math yourself — just understand what each number *means*.
4. **Concurrency basics** — threads, race conditions, and simple thread-safe signaling
   primitives like `threading.Event` (see [Section 6](#6-concurrency-how-we-record-while-listening-for-a-stop-key)).
   You do **not** need to learn complex lock-based programming to build this project —
   one `Event` is enough.
5. **Working with external processes** — what `PATH` is, how the OS finds an
   executable by name, and how Python's `subprocess` module runs external programs and
   captures their output.
6. **CLI design** — `argparse`, meaningful exit codes, and designing clear error
   messages that tell the user *what to do next*, not just *what went wrong*.
7. **What a machine learning model is, at a black-box level** — you feed it input, it
   gives you output, based on patterns learned from training data. You do not need to
   understand backpropagation to *use* Whisper — you need to understand its **inputs and
   outputs** and its **practical requirements** (like needing `ffmpeg`).
8. **API integration basics** — environment variables for secrets (never hard-code an
   API key), HTTP clients, and handling network failures gracefully.
9. **Software architecture** — splitting a program into single-responsibility modules
   (see [Section 5](#5-system-architecture-and-data-flow)), and designing small, focused function
   signatures (`transcribe(wav_bytes) -> str`) so modules don't need to know each
   other's internals.
10. **Dependency management** — virtual environments, `pyproject.toml`, and lockfiles
    (this project uses [`uv`](https://docs.astral.sh/uv/)) so your project's exact
    dependency versions are reproducible on any machine.

---

## 13. A Suggested Learning Path

A hands-on way to build up to this project, one small working program at a time:

1. **Record a WAV file from your microphone** using `soundcard` (or `sounddevice`) and
   save it to disk. Just steps 1-2 of the pipeline in [Section 2](#2-the-problem-broken-down-from-first-principles).
2. **Play that WAV file back** and print its sample rate/channels/duration, to confirm
   you understand the format from [Section 4](#4-how-digital-audio-actually-works).
3. **Add a keyboard listener** with `pynput` that prints "stop pressed!" — practice the
   two-threads-plus-a-flag pattern from [Section 6](#6-concurrency-how-we-record-while-listening-for-a-stop-key), separate from audio entirely.
4. **Combine 1 and 3**: record until the user presses a key (instead of a fixed
   duration).
5. **Feed a recorded WAV file into `openai-whisper`** and print the resulting text —
   this is the entire "magic" step, and by now you'll understand it's really just a
   function call: `model.transcribe(path)`.
6. **Wrap it in a CLI** with `argparse` (flags for engine choice, stop key, max seconds).
7. **Make it pretty** with `rich` — panels for status/instructions/errors.
8. **Add persistence** — prompt the user to save the transcript/audio, using the
   "temporary by default, kept only if explicitly requested" pattern from this project.

By the end of step 8, you will have rebuilt the core of this project yourself, and you
will genuinely understand every piece — because you built each piece in isolation
before combining them, exactly the way this document broke the problem down.

---

## 14. One Paragraph Summary Feynman Style

- Sound is just numbers changing over time.
- We grab those numbers from a microphone or speaker using a library that talks to the
  operating system (`soundcard`).
- We pack them into a standard `.wav` file (using Python's built-in `wave` module) —
  remember, WAV is just PCM samples with a small descriptive header in front.
- We keep grabbing samples in a loop until either a timer runs out or a background
  thread notices you pressed a key (using `threading.Event` + `pynput`).
- We hand that file to a pretrained neural network (`openai-whisper`, or its cloud
  version via the `openai` SDK) that has learned, from huge amounts of example speech,
  which patterns of sound correspond to which words.
- It hands back plain text.
- (Optionally) a tiny speech-detector (`silero-vad`) trims out the silence first, or — in
  `--stream` mode — cuts the audio at natural pauses so each sentence is transcribed the
  moment you finish saying it, instead of only at the very end.
- We show that text nicely (`rich`) and ask if you want to keep the transcript and/or
  the audio, cleaning up everything temporary by default.
- Nothing here is "magic" — it's four well-understood sub-problems (capture, control
  flow, recognition, presentation), each solved by a library built specifically for
  that job, wired together by a thin layer of orchestration code in `main.py`.
