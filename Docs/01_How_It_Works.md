# 01 · How it works: from sound to text

> Prerequisites: [00 · Start here](00_Start_Here.md). No audio or machine-learning knowledge needed.

**The question:** What happens between me speaking and the words appearing?

**The short answer:** The microphone turns sound into a stream of numbers; a small detector marks where speech
starts and stops; a speech engine turns each stretch of speech into words. Recording and recognising run side
by side, so neither waits for the other.

## The picture

```mermaid
flowchart TD
    A["Air pressure"] -->|"electrical signal"| B["Microphone + Windows"]
    B -->|"16 kHz mono float32"| C["Frames of 512 samples"]
    C -->|"one frame"| D["VAD"]
    D -->|"speech probability 0..1"| E["Segmenter"]
    C -->|"the same frame"| E
    E -->|"audio of one sentence"| F["Speech engine"]
    F -->|"grey draft / final text"| G["Your screen"]
```

Text version: pressure → numbers → 32 ms pieces → "speech?" score → sentence audio → words.

## Walk-through from first principles

### 1. Sound is numbers

Sound is air pressure going up and down very fast. A microphone turns that pressure into a voltage. Windows
measures the voltage many times per second; each measurement is a **sample**, a number between -1 and 1.
AUTT asks Windows for **16,000 samples per second** (the **sample rate**, 16 kHz) from **one channel**
(mono). That is enough for speech, and it is the rate the speech models were trained on. Windows itself
converts the device's native rate to 16 kHz ([sources/soundcard_source.py](../src/autt/sources/soundcard_source.py)).

One second of sound is therefore 16,000 numbers. AUTT keeps them in memory; there is no temporary file and
no ffmpeg step.

### 2. Frames: small, equal pieces

AUTT reads the stream in **frames** of 512 samples. 512 / 16,000 = 0.032 s, so one frame is **32 ms**. The
voice detector expects exactly this size ([vad_onnx.py](../src/autt/vad_onnx.py)).

```text
samples:  |.....512.....|.....512.....|.....512.....|.....512.....|
time:     0 ms         32 ms         64 ms         96 ms        128 ms
          frame 0       frame 1       frame 2       frame 3
```

### 3. The voice detector (VAD)

A **VAD** (voice activity detector) is a tiny neural network. It looks at one frame, and the frames before it,
and answers with a **probability**: 0 means "surely not speech", 1 means "surely speech". AUTT uses
**Silero VAD v6**, a 1.2 MB file that already ships inside the faster-whisper package. It is run with
onnxruntime, so PyTorch is not needed. The detector keeps a small memory of what it heard before (its
**state**), which is why it must see the frames in order.

Real output for `tests/data/short_2s.wav` ("Please send me the report today."), one line every 4 frames:

```text
 0.00 s  0.02  #
 0.13 s  0.01  
 0.26 s  0.91  ###########################
 0.38 s  0.98  #############################
 0.51 s  0.99  ##############################
 ...
 1.66 s  0.99  ##############################
 1.79 s  0.06  ##
 1.92 s  0.02  #
```

### 4. The segmenter: from "speech?" to sentences

The **segmenter** ([segmenter.py](../src/autt/segmenter.py)) turns the per-frame probabilities into
**segments**, roughly one sentence each. Its rules, with their default values:

| Rule | Value | Why |
|---|---|---|
| Start a segment | probability ≥ 0.5 | a clear sign of speech |
| Keep it open | probability ≥ 0.35 | a lower bar (hysteresis), so a soft syllable does not end the sentence |
| End it (pause) | 0.6 s below 0.35 (19 frames = 0.608 s) | a breath is shorter than a real pause |
| Pre-roll | 0.4 s of sound *before* the start (13 frames) | 0.2 s cut off the first word in testing; 0.4 s did not |
| Tail | 0.3 s kept after the last speech | word endings are quiet |
| Too short | under 0.25 s of speech is discarded | a click or a cough, not a word |
| Too long | split near 6 s at a 0.2 s dip; hard cut at 10 s with 0.3 s overlap | the engine slows down sharply on long audio ([04](04_Latency_Budget.md)) |

```text
probability  ....::::|||||||||||||||||::|||||||||||........................
                      ^ start (>= 0.5)                ^ last speech  ^ 0.608 s quiet -> end
segment      [ pre-roll 0.4 s ][   speech ...                 ][tail]
```

```mermaid
stateDiagram-v2
    [*] --> Idle
    Idle --> Open: "probability >= 0.5"
    Open --> Idle: "0.6 s quiet: end (pause)"
    Open --> Idle: "Stop pressed: end (flush)"
    Open --> Idle: "under 0.25 s of speech: discard"
    Open --> Open: "6 to 10 s long: end (cap), next starts"
```

### 5. The engine turns a segment into words

The **engine** takes the float32 samples of one segment and returns text. Parakeet V3 is the default;
[03 · Engines and languages](03_Engines_and_Languages.md) compares them. Only audio the VAD confirmed as speech
is sent to the engine, because Parakeet can invent words from pure noise
([session.py](../src/autt/session.py)).

### 6. Grey drafts and locked sentences

While a segment is open, AUTT sends its audio so far to the engine for every new second of sound and shows
the result in grey: a **partial**. When the pause rule ends the segment, the whole sentence is transcribed
once more and shown in normal colour: a **final**. To save time, AUTT starts that last transcription early,
after 0.3 s of quiet, and simply *commits* it if the pause reaches 0.6 s.

### 7. Two threads, so recording never waits

A **thread** is an independent line of work inside one program. AUTT uses two for each recording:

```mermaid
flowchart LR
    A["Capture thread: autt-capture"] -->|"lock / commit jobs, in order"| Q["Priority queue"]
    A -->|"newest preview only"| S["Partial slot"]
    Q -->|"first"| W["Engine thread: autt-engine"]
    S -->|"when the queue is empty"| W
    W -->|"partial / final / stopped events"| U["Window or terminal"]
```

- The **capture thread** reads frames, keeps every sample (as 16-bit integers, about 1.9 MB per minute),
  runs the VAD and the segmenter, and hands out jobs. It never calls the engine, so it never falls behind.
- The **engine thread** is the only one that calls the engine and the only one that sends events, so events
  always arrive in a sensible order.
- Jobs that lock text in go into a queue and always run first. A preview goes into a one-place **slot**:
  a newer preview replaces an older one that has not started yet ("latest wins").

Stop closes the audio source. The capture thread finishes the open segment, the engine thread works through
what is left, and only then is the full transcript returned.

## An analogy

A court stenographer team: the **recorder** (capture thread) keeps the tape running no matter what. A
**doorman** (VAD + segmenter) rings a bell when someone starts and stops talking. The **typist** (engine
thread) writes drafts in pencil (grey) while someone talks, and the clean copy in ink (final) when they pause.

Where it breaks: a human typist would never throw away a draft unread. AUTT's typist does, on purpose: if a
newer draft is waiting, the older one is dropped, because only the newest one is worth showing.

## Real numbers

| What | Value | Source |
|---|---|---|
| Frame | 512 samples = 32 ms | code constant |
| VAD file | 1,245,151 bytes | measured on disk, 2026-11-29 |
| VAD cost | 0.2-0.4 % of real time | spike S1, 2026-11-28 |
| VAD vs the PyTorch version | worst boundary difference 64 ms on 8 segments | spike S1, 2026-11-28 |
| Recording kept in memory | 16-bit, 1,920,000 bytes per minute | 16,000 × 2 bytes × 60 |

Spike results are recorded in [AUTT_v2_Design_and_Plan.md](../Agent/Plans/AUTT_v2_Design_and_Plan.md).

## What can go wrong

- **A cough or click.** It starts a segment, but less than 0.25 s of speech is discarded; no text appears.
- **Noise only.** Nothing reaches the engine unless the VAD calls it speech, so no invented words appear.
- **A long sentence without a pause.** It is split near 6 s at a natural dip, or cut at 10 s with 0.3 s of
  shared sound. A word repeated at the join is removed (up to three words).
- **The device is unplugged.** AUTT tries to reopen it 3 times. If that fails you see an error, and
  everything already captured is still transcribed.

## Try it

See the voice detector's opinion of a test clip:

```powershell
@'
from pathlib import Path
from autt.doctor import read_wav
from autt.vad_onnx import StreamVAD

audio = read_wav(Path("tests/data/short_2s.wav"))
for i, p in enumerate(StreamVAD().feed(audio)):
    if i % 4 == 0:  # one line every 4 frames = 128 ms
        print(f"{i * 0.032:5.2f} s  {p:4.2f}  " + "#" * round(p * 30))
'@ | uv run python -
```

The first lines of its output are shown in step 3 above: low until 0.26 s, near 1.0 while the words are
spoken, and low again from 1.79 s.

## Recap

- Sound becomes 16,000 numbers per second, read in 32 ms frames.
- The VAD scores each frame; the segmenter turns the scores into sentences with clear rules.
- One thread records, another transcribes, so slow transcription never loses sound.

**Explain it back:** Why does a segment start 0.4 s *before* the frame that triggered it?

Next: [02 · pywebview explained](02_pywebview_Explained.md)
