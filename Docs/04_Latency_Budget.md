# 04 · Latency budget: where the second goes

> Prerequisites: [01 · How it works](01_How_It_Works.md) (frames, segments, partial and final) and
> [03 · Engines and languages](03_Engines_and_Languages.md) (engine speed).

**The question:** Why does grey text appear about a second after I start talking, and why does the final
text arrive about a second after I pause?

**The short answer:** AUTT waits for one second of a sentence before it tries a draft, and for 0.6 s of quiet
before it calls a sentence finished. Parakeet itself needs only 0.1-0.4 s; most of the second is waiting on
purpose.

## The picture

One sentence, on one time line (seconds after the voice detector first hears speech):

```text
audio     |pre-roll|=========== you are speaking ===========|.... quiet ....
          -0.42    0                                        S     S+0.32  S+0.61
segment   [ opens with up to 0.42 s of sound from before the trigger ...

draft     at 1.0 s of segment audio  ->  engine 0.09 s  ->  grey text   (about 0.6-1.1 s after you start)
final     tentative transcription at S+0.32 ...... commit at S+0.61  ->  normal text (about 0.7-1.0 s after S)
Stop      source closes -> last segment flushed -> engine -> full transcript (0.09-0.37 s)
```

`S` is where your last word ends.

```mermaid
sequenceDiagram
    participant C as Capture thread
    participant E as Engine thread
    participant U as Window
    C->>E: partial job (1 s of the sentence)
    E->>U: partial: grey text
    C->>E: tentative job (0.32 s of quiet)
    Note over C: quiet reaches 0.61 s: segment ends
    C->>E: commit (reuse the tentative result)
    E->>U: final: normal text
```

## Walk-through from first principles

**Latency** is the time between something happening and you seeing its result. A **latency budget** splits
that time into stages, so you can see which stage to make faster. AUTT has three moments that matter.

### Moment 1: the first grey text

1. The segment opens on the first frame with probability ≥ 0.5. It already holds up to 13 frames (0.416 s) of
   sound from *before* that frame: the **pre-roll**.
2. A draft is requested when the segment holds **1 s** of audio (`partial_interval_s = 1.0`). With a full
   pre-roll that is 0.58 s after the trigger. The test clips start speaking only 0.16-0.26 s into the file, so
   their pre-roll is shorter and the wait was 0.74-0.84 s.
3. Parakeet transcribes about 1 s of audio in about 0.09 s (spike S4).
4. Handing the job between threads, the replay's own pacing and the first call after loading add the rest;
   these were not measured separately.

### Moment 2: the sentence is locked

1. After 10 quiet frames (0.32 s) AUTT starts a **tentative** transcription of the whole sentence.
2. At 19 quiet frames (0.608 s) the pause rule ends the segment. If the tentative transcription covered
   exactly that audio, its result is committed with no second engine call.
3. So the final arrives at about the larger of 0.61 s and (0.32 s + engine time), plus any wait for a draft
   that was already running (the engine does one job at a time).

### Moment 3: after Stop

Stop closes the audio source. The segmenter finishes the open sentence (a "flush"), the engine transcribes
what is left, and the full transcript is ready. There is no model loading after Stop: the window loads the
model when it opens.

### Why not wait less?

- A **shorter pause rule** would end sentences at breaths. 0.6 s is the value the design spike tested;
  shorter values were not measured.
- **Drafts more often than every second** would keep the engine busy with drafts that are replaced at once.
- **Long segments are capped at 10 s**, because Parakeet's time grows sharply after about 12 s of audio
  (table below).

## An analogy

Live TV subtitles. The subtitler waits for a few words before typing, because a single word is often wrong;
then waits for a pause before finalising a line. Waiting longer means more accurate but later text.

Where it breaks: TV subtitles are rarely rewritten on screen. AUTT's grey drafts are rewritten every second
until the sentence is locked.

## Real numbers

**Session replay, measured 2026-11-29** on the development laptop: the real VAD, segmenter, both threads and
Parakeet, fed by `FakeSource` at real speed (one 32 ms frame every 32 ms), language `en`, three runs each.
"Speech start/end" is where the VAD probability first/last reaches 0.5 in the clip. The window's own delivery
time is **not** included.

| Clip | First grey text after speech start | Final after the last word (with a pause) | Stop at the last word → transcript | Stop mid-sentence → transcript |
|---|---|---|---|---|
| `short_2s.wav` (2.5 s) | 0.90-1.06 s | 0.71-0.83 s | 0.13-0.15 s | 0.09-0.11 s |
| `medium_5s.wav` (6.2 s) | 0.99-1.14 s | 0.86-1.00 s | 0.26-0.37 s | 0.16-0.19 s |

**Earlier measurements, 2026-11-28** ([design plan](../Agent/Plans/AUTT_v2_Design_and_Plan.md)):

| What | Value |
|---|---|
| First grey text, real VAD + Parakeet at real-time pace (task T9) | 0.82-0.85 s |
| Parakeet time vs audio length (spike S4) | 0.09 s @ 1 s, 0.25 @ 6 s, 0.37 @ 10 s, 0.46 @ 12 s, **0.94 @ 14 s** |
| Draft lag, simulation (spike S4) | p50 0.19 s, p95 0.45 s, max 0.53 s; busier run p95 1.06 s |
| Window delivery: `evaluate_js` (spike S2) | 20 calls in 13-17 ms; the pump waits at most 0.05 s for the first event |
| The old app (openai-whisper small, loaded *after* Stop) | 3.6 s load + about 4.1 s imports + 4.19-6.49 s transcription: about 12-14 s after Stop, nothing before (sum of separately measured parts) |

Not measured: the full path from microphone to pixels in the real window. A repeatable latency script
(`scripts/bench_latency.py`) is planned.

## What can go wrong

- **A busy computer.** Drafts arrive less often (older drafts are dropped) and finals are later. The simulation
  on a busier machine had a p95 draft lag of 1.06 s instead of 0.45 s.
- **A slower engine.** faster-whisper small needed over 2 s per call on 2026-11-29, so its drafts refresh about
  every 2-3 s ([03](03_Engines_and_Languages.md)).
- **A draft is running when you pause.** The final waits for it, because the engine does one job at a time
  (seen above: the 6.2 s clip's final is slower than the 2.5 s clip's).
- **Speaking without pauses.** The sentence is split near 6 s or at 10 s, so text still locks in.

## Try it

Replay a test clip at real speed through the real session and watch the events arrive:

```powershell
@'
import time
import numpy as np
from pathlib import Path
from autt import offline
from autt.doctor import read_wav
from autt.engines import registry
from autt.session import TranscriptionSession
from autt.sources.fake import FakeSource

offline.enforce()
speech = read_wav(Path("tests/data/medium_5s.wav"))
audio = np.concatenate([speech, np.zeros(32000, np.float32)])  # the clip, then 2 s of quiet
engine = registry.get_engine("parakeet")
engine.load()  # the window does this when it opens, before you press Play

t0 = time.perf_counter()
def show(event):
    print(f"{time.perf_counter() - t0:5.2f} s  {event.kind:<8} {event.text[:70]}")

session = TranscriptionSession(FakeSource(audio, pace_s=0.032), engine, "en", show)
session.start()
time.sleep(len(audio) / 16000)  # wait as long as the audio lasts, like a real microphone
session.stop()
'@ | uv run python -
```

Output (2026-11-29). Speech in this clip runs from 0.16 s to 5.41 s:

```text
 0.00 s  status   listening
 1.32 s  partial  Hello team
 2.41 s  partial  Hello team. I am testing the
 3.49 s  partial  Hello team. I am testing the new transcription app
 4.59 s  partial  Hello team, I am testing the new transcription app and checking how qu
 5.72 s  partial  Hello team, I am testing the new transcription app and checking how qu
 6.40 s  final    Hello team. I am testing the new transcription app and checking how qu
 8.33 s  stopped  Hello team. I am testing the new transcription app and checking how qu
```

Drafts arrive about once a second; the final arrives 0.99 s after the last word. `stopped` comes at 8.33 s
because the script waits for the 2 s of quiet before it presses Stop.

## Recap

- First grey text: wait for 1 s of the sentence, then about 0.1 s of Parakeet.
- Final text: transcription starts at 0.32 s of quiet and is committed at 0.61 s.
- After Stop: 0.09-0.37 s measured, because the model is already loaded.

**Explain it back:** If you wanted drafts sooner, which number would you change, and what would it cost?

Next: [05 · Themes](05_Themes.md)
