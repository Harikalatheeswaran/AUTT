# AUTT Change Log

## 2026-09-01 — Silence detection (Silero VAD) + live streaming transcription

Added voice activity detection and a live (streaming) transcription mode, plus the
supporting refactor, docs, and tests.

### New features

- **Voice Activity Detection (VAD)** — the app now detects which parts of a recording are
  actually speech and drops the silence before transcription. This makes Whisper faster
  (it no longer processes silent stretches) and produces cleaner transcripts. Enabled by
  default; disable with `--no-vad`.
- **Live / streaming mode (`--stream`)** — transcribes each utterance as you pause,
  instead of once at the very end. The transcript grows in real time in a live panel.
  Combine with `--source system` to live-caption a meeting or video.

### New files

- `src/autt/vad.py` — **batch** silence trimming. `trim_silence(wav_bytes)` makes a
  16 kHz mono copy of the recording, uses **Silero VAD** (`get_speech_timestamps`) to
  find the speech ranges, and returns a new WAV containing only those ranges sliced from
  the *original* full-quality audio. Best-effort: raises `VADError` if the dependency/model
  is missing, and returns audio unchanged if no speech is detected.
- `src/autt/streaming.py` — **live** segmentation + transcription. `stream_transcribe(...)`
  runs a background producer thread that pushes 50 ms audio blocks onto a `queue.Queue`,
  while the main thread feeds them through Silero's streaming `VADIterator` (512-sample
  windows at 16 kHz), cuts the audio at each speech start/end boundary, and transcribes
  each finished utterance inline — keeping transcript ordering and UI updates
  single-threaded/safe. Returns `(full_wav, transcript, duration)`.

### Changed files

- `src/autt/audio.py` — extracted `resolve_capture_device(source, device_option)` (shared
  by the batch recorder and the streaming pipeline) so device handling lives in one place;
  `record_audio()` now uses it.
- `src/autt/ui.py` — added `live_transcript_panel(text, status)` for the streaming display.
- `src/autt/main.py` — added `--no-vad` and `--stream` flags, a `run_streaming()` helper
  that drives `stream_transcribe` inside a Rich `Live` panel, and branched the main flow
  between the batch and streaming paths. The batch path applies `trim_silence()` unless
  `--no-vad`, falling back to the full recording on `VADError`.
- `pyproject.toml` — added the `silero-vad>=5.1` dependency (installs `silero-vad` +
  `torchaudio`).
- `tests/test_autt.py` — added `test_trim_silence_empty_audio_returns_input_unchanged`
  (deterministic; exercises the safe early-return path without downloading the VAD model).

### Documentation

- `README.md` — documented the VAD/`--no-vad`/`--stream` behavior in a new "Silence
  detection (VAD) and live mode" subsection, added `silero-vad` to the manual pip install
  line, and added `vad.py` / `streaming.py` to the project-structure tree.
- `Concept & Problem Solving.md` — added **Section 8: Silence Detection And Live Streaming
  With Silero VAD** (Feynman-style explanation of what VAD/Silero VAD are, the 16 kHz /
  512-sample rule, how batch trimming and live streaming work, and which files hold the
  logic), renumbered the following sections (old 8–13 → 9–14), updated the Index, added a
  `silero-vad` row to the toolbox table, added `vad.py` / `streaming.py` entries to the
  file-by-file walkthrough, and added a summary bullet.

### Tests

- `uv run pytest -q` → **5 passed** (was 4; +1 for the new VAD test).

### Notes / decisions

- VAD detection runs on a downsampled 16 kHz mono *copy*; the audio that is kept and
  transcribed always stays at full recording quality.
- Streaming uses a single producer thread + inline transcription (not a third thread) so
  no audio is dropped while Whisper works, and transcript order / live UI updates stay
  simple and safe.
- This is *utterance-level* streaming (updates per pause), not word-by-word partials;
  word-level live captioning would require a streaming-capable ASR (e.g. `faster-whisper`
  with rolling windows) as a future step.
