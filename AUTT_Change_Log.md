# AUTT — Change Log

<a id="index"></a>
## Index

- [v2.1 - Silence detection (Silero VAD) and live streaming](#change-v2-1)
- [v3.0.0 - Window, live text in about a second, offline by default](#change-v3-0-0)

Entries run oldest first; the newest is at the bottom and is marked **LATEST**.

---
---
---

<a id="change-v2-1"></a>
# v2.1 - Silence detection (Silero VAD) and live streaming

**Ticket:** Owner request (no ticket): skip silence before transcription, and show text while recording instead of only at the end. <br>
**Branch:** `main` <br>
**Scope:** Terminal app (`uv run autt`). Batch silence trimming, an utterance-level live mode, the supporting refactor, docs and one test. <br>

## 2026-09-01

**Author:** uif52512 (Hari)

### 1. Reported behaviour and findings

- Whisper transcribed the whole recording, including long silent stretches, which made it slower and the transcript noisier.
- Text appeared only once, after the recording ended.

### 2. Root cause and fix

| Area | Cause | Change |
|---|---|---|
| Silence (`src/autt/vad.py`, new) | Every second of audio, speech or not, went to Whisper. | `trim_silence(wav_bytes)` makes a 16 kHz mono copy, finds speech with Silero VAD (`get_speech_timestamps`) and returns only those ranges, cut from the original full-quality audio. Raises `VADError` if the model is missing; returns the audio unchanged if no speech is found. On by default; `--no-vad` turns it off. |
| Live text (`src/autt/streaming.py`, new) | Transcription ran once, after Stop. | `--stream`: a producer thread puts 50 ms blocks on a `queue.Queue`; the main thread runs Silero's `VADIterator` (512-sample windows at 16 kHz), cuts at each utterance end and transcribes it inline. Combine with `--source system` to caption a meeting or video. |
| Devices (`src/autt/audio.py`) | Device handling was inside the recorder. | `resolve_capture_device(source, device_option)` shared by the batch and streaming paths. |
| UI (`src/autt/ui.py`, `src/autt/main.py`) | No live display. | `live_transcript_panel(text, status)`; `--no-vad`, `--stream` and `run_streaming()` in `main.py`. |
| Dependencies (`pyproject.toml`) | - | `silero-vad>=5.1` (pulls `torchaudio`). |

### 3. Proof: before and after

| Behaviour | Before | After |
|---|---|---|
| Silent stretches | Sent to Whisper | Trimmed (unless `--no-vad`) |
| Text during recording | None | One line per utterance with `--stream` |

### 4. Probes and validation

| Check | Result and scope |
|---|---|
| `uv run pytest -q` | **5 passed** (was 4). New: `test_trim_silence_empty_audio_returns_input_unchanged` (the early-return path, without downloading the VAD model). |
| Documentation | `README.md`: "Silence detection (VAD) and live mode" section. `Concept & Problem Solving.md`: new section 8 on Silero VAD (later sections renumbered 9-14). |

### 5. Data / models

The Silero VAD model is fetched by the `silero-vad` package. Detection runs on a 16 kHz mono copy; the transcribed audio keeps the recording's quality.

### 6. Limitations and follow-ups

- Live mode is per utterance (after each pause), not word by word. Word-level drafts would need a faster engine with rolling windows (done in v3.0.0).
- Transcription in live mode runs inline on the main thread, so a slow utterance delays the next update.

### 7. Closure review

Both features worked in the terminal and the suite passed (5/5).

### Summary

| Requirement | Status |
|---|---|
| Skip silence before transcription | Done (`--no-vad` to disable) |
| Text while recording | Done, per utterance (`--stream`) |
| Tests | 5 passed |

---
---
---

<a id="change-v3-0-0"></a>
# v3.0.0 - Window, live text in about a second, offline by default

**LATEST FIX (most recent change)**

**Ticket:** Owner request (no ticket): a friendlier UI, text within 1-2 s while talking, one-click copy after Stop, privacy first (inspired by Wispr Flow and the open-source [Handy](https://github.com/cjpais/Handy)), Windows first. <br>
**Branch:** `main` <br>
**Scope:** Whole app rewritten: engines, audio pipeline, pywebview window, CLI, model setup, offline guard, `autt doctor`, standalone build, learning docs. Version `0.1.0` in `pyproject.toml` → **`3.0.0`**. Windows only; Termux/Linux deferred. <br>

## 2026-11-29

**Author:** uif52512 (Hari)

### 1. Reported behaviour and findings

- **Too slow.** After Stop, v2 loaded openai-whisper small and then transcribed: about **12-14 s** before any text (3.6 s load + about 4.1 s imports + 4.19-6.49 s transcription; separately measured parts, design plan).
- **Text only at the end.** `--stream` gave one line per utterance, transcribed inline on the main thread.
- **Terminal only.** No window, no copy button, no theme.
- **Heavy and online by accident.** openai-whisper and torch were required; models were fetched by libraries on first use, with no guard against other network use.

### 2. Root cause and fix

| Area | Cause | Change |
|---|---|---|
| Engine | openai-whisper small on CPU, loaded after Stop. | **Parakeet V3** (ONNX, int8, `onnx-asr`) is the default; **faster-whisper** for languages Parakeet does not cover (Tamil, Hindi...); **openai-whisper** optional (`whisper-legacy` extra, installs torch); **OpenAI API** opt-in and online. `engines/` with a registry; the model loads when the window opens. |
| Live text | Transcription ran on the same thread as capture. | `session.py`: a capture thread and an engine thread joined by a job queue. `segmenter.py`: a grey draft every 1 s of a sentence, locked after 0.61 s of quiet (tentative transcription from 0.32 s), sentences capped at 10 s. `vad_onnx.py`: Silero VAD through onnxruntime (no torch). |
| Audio path | Temp WAV file + ffmpeg before every transcription. | Audio goes from memory to the engine. `sources/`: soundcard (WASAPI, 16 kHz mono from Windows, microphone or speaker loopback, reconnects 3 times, Windows error codes in words) and a fake source for tests. |
| UI | Terminal only. | `gui/` (pywebview + WebView2): round green ▶ / red ■ button, live grey/final text, level meter, **Copy all**, **Save transcript**, **Save audio (WAV)** with a save prompt; tabs Transcribe, Languages, Info, Docs, About; themes Light, **Dark** (default), Joker; `uv run autt --cli` keeps the Rich terminal. |
| Languages | No language control. | `languages.py`: Parakeet's 25 languages, Auto or a hint, refuses an engine/language pair that does not work and names the right engine. |
| Models | Downloaded by libraries on first use. | `models.py` + `autt setup` / the Download button: confirm, check disk (size × 1.15), download into `<model>.partial`, check files, rename. Stored in `%LOCALAPPDATA%\AUTT\models`, never in Git. |
| Privacy | No guard. | `offline.py`: Python socket functions refuse non-loopback hosts unless an action you started (download, OpenAI engine) opens `allow_network(reason)`; `HF_HUB_OFFLINE=1`. |
| Paths | Fixed folders. | `paths.py` + `settings.py`: every folder resolved at run time, `AUTT_DATA_DIR` / `AUTT_MODELS_DIR` / `AUTT_AUDIO_DIR` overrides, UI labels like `AUTT/models` instead of full paths. Settings saved atomically; old `super-dark` becomes `dark`. |
| Diagnostics | None. | `doctor.py` (`uv run autt doctor`): Python, packages, WebView2, microphone permission, devices, models; `--engine` / `--wav` time a real transcription. Offline, records nothing. |
| Packaging | None. | `scripts\build.py` + `app_build.py` + the **⋯ → Build app…** dialog: PyInstaller folder app in `Builds\AUTT` (`AUTT.exe`, `autt-cli.exe`), optional bundled models, torch and icon. |
| Docs and skills | One concept file. | `Docs/` (9 pages, first principles, Mermaid/ASCII, measured numbers); README rewritten with an `autt doctor` section; agent skills in `.github/skills` and `Agent/Skills` (13 each), design plan in `Agent/Plans`. |

Files: **new** `app_build.py`, `doctor.py`, `languages.py`, `models.py`, `offline.py`, `paths.py`, `recordings.py`, `segmenter.py`, `session.py`, `settings.py`, `setup_cmd.py`, `vad_onnx.py`, `engines/`, `sources/`, `gui/` (with `web/`), `scripts/`, `tests/` (23 new test files + `conftest.py`, `helpers.py`, `data/`), `Docs/`, `.github/`, `Agent/`, `.gitattributes`. **Changed** `main.py`, `ui.py`, `pyproject.toml`, `uv.lock`, `.gitignore` (`Builds/`), `README.md`. **Removed** `streaming.py`, `transcriber.py`. **Kept but unused by v3**: `vad.py` (still covered by `tests/test_autt.py`), `ffmpeg_support.py`, `banners.py`.

Bugs found and fixed during development (before this release):

| Bug | Fix |
|---|---|
| Emoji device icons crashed printing on a CP1252 Windows console | `main.py` switches the console streams to UTF-8 (`errors="backslashreplace"`) |
| The offline guard was written but never switched on, so `Mode: OFFLINE` was only a label | `offline.enforce()` now runs in `main()` and in the window's start-up |
| Built app could not find `onnx-asr` package metadata | `scripts/autt.spec` copies it (`copy_metadata("onnx-asr")`) |
| `autt doctor` printed `[OK]` for a package that failed while loading | Each package is really imported; a load failure prints `[FAILED]` with the reason |
| Build dialog could lose log lines (or the finish message) sent before `start_build` answered | `app.js` marks the build as running and clears the log *before* calling `start_build`; the command line is added on top afterwards |
| Build disk-space check could use the value from when the dialog opened | Free space is checked again when you press Build (`gui/api.py`), and by `app_build.main()` before the uv step and again before downloads and packing |
| `--no-install-project` was passed to `uv run` | Used only in `uv sync --locked --group build --no-install-project --inexact` |

**Breaking changes:** `--stream` and `--no-vad` are gone (live text is always on). Models are no longer fetched on first use: download them once with the Download button or `uv run autt setup`. A plain `uv sync` removes the `whisper-legacy` extra; repeat `--extra whisper-legacy`.

### 3. Proof: before and after

| Moment | v2.1 | v3.0.0 (measured 2026-11-29, Parakeet, real VAD + segmenter + threads, replayed at real speed) |
|---|---|---|
| First text while talking | none (or after each utterance with `--stream`) | grey draft **0.90-1.14 s** after speech starts |
| Sentence locked after a pause | - | **0.71-1.00 s** after the last word |
| Stop → full transcript | about 12-14 s | **0.09-0.37 s** |
| Copy | select text in the terminal | **Copy all**, one click |
| Default install | torch required | no torch (`.venv` 333 MB) |

Details and the replay script: [Docs/04_Latency_Budget.md](Docs/04_Latency_Budget.md). Engine timings: [Docs/03_Engines_and_Languages.md](Docs/03_Engines_and_Languages.md) (Parakeet 0.31-0.43 s per clip; faster-whisper small 2.3-2.8 s with `en`, 4.6-5.2 s with auto-detect).

### 4. Probes and validation

| Check | Result and scope |
|---|---|
| `uv run --no-sync pytest -q -p no:cacheprovider` | **302 passed, 2 skipped** in 49.05 s (2026-11-29). Fake devices and engines; `slow` tests load real models only when present. |
| `uv run autt doctor` | Exit 0, 2.8 s; all packages, WebView2 158.0.4370.45, microphone allowed, 2 devices, 3 of 5 models present. |
| `uv run autt doctor --engine` (3 runs each) | Parakeet: load 1.8-3.2 s, transcription 0.31-0.43 s. faster-whisper small: 4.97-6.05 s (auto-detect). |
| Theme contrast (`tests/test_themes.py`) | 6 passed; every text pair ≥ 4.5:1, controls ≥ 3:1. |
| Offline guard (`tests/test_offline.py`) | 25 passed; `example.com` blocked, loopback allowed. Spike S6: 0 connection attempts while loading and transcribing. |
| `Docs/` | 12 Mermaid diagrams rendered in headless Microsoft Edge (Mermaid 12.4.0), all OK; fences closed; every relative link resolves; pages 111-198 lines. |
| Standalone build | Built and checked during development (`autt-cli.exe doctor --engine`). The folder in `Builds\AUTT` is still version 0.2.0; rebuild for 3.0.0. |

### 5. Data / models

| Model | Size | Source |
|---|---|---|
| `parakeet-v3-int8` (default) | 671 MB | Hugging Face `istupakov/parakeet-tdt-0.6b-v3-onnx`, CC-BY-4.0 |
| `faster-whisper-small` / `-base` | 486 / 148 MB | Hugging Face `Systran/...`, MIT |
| `openai-whisper-small` / `-base` | 484 / 145 MB | OpenAI download, SHA-256 checked, MIT |

No model is stored in Git (GitHub blocks files over 100 MiB).

### 6. Limitations and follow-ups

- **Not re-tested by the assistant on the final code:** the native window with a real microphone. The owner will test the GUI.
- **Planned, not built:** installing openai-whisper from inside the window (T12; the window shows the command), `initialize.ps1` one-step setup (T13), `scripts/bench_latency.py` for window end-to-end latency (T14), `scripts/offline_proof.ps1` to watch WebView2 and child processes (T15).
- The offline guard covers Python sockets only; WebView2's own network use was not measured.
- A build including torch was not produced.
- Windows only. Termux/Linux are deferred; the build script stops with a clear message on Linux.
- No log file: warnings print to the terminal that started AUTT.
- Phase 2 ideas (from Handy): global hotkey, auto-paste, small overlay, tray icon, history, custom vocabulary and filler-word removal.

### 7. Closure review

The three goals are met on this laptop: drafts in about a second, a final transcript within 0.4 s of Stop, and one-click copy. The suite passes (302 passed, 2 skipped) and the doctor passes. The default install has no torch and stays offline except for downloads and the opt-in OpenAI engine.

### Summary

| Requirement | Status |
|---|---|
| GUI by default, `--cli` for the terminal | Done (pywebview window; Rich CLI) |
| Text within 1-2 s while talking | Done: 0.90-1.14 s measured (replay, engine side) |
| Copy all after Stop | Done |
| Parakeet V3 default, faster-whisper and openai-whisper selectable, language option | Done |
| Torch optional | Done (`whisper-legacy` extra) |
| Save audio with a prompt to `AUTT/Audio` | Done |
| Three themes, Dark default, brighter buttons | Done; contrast tested |
| No hard-coded paths | Done (`paths.py`, overrides, `AUTT/...` labels) |
| Offline by default | Done for Python; WebView2 check planned (T15) |
| `autt doctor`, README, `Docs/` | Done |
| Standalone exe in `Builds\` | Done (rebuild for 3.0.0 pending) |
| In-app torch install, `initialize.ps1`, latency and offline-proof scripts | Planned (T12-T15) |
| Window + real microphone on final code | Owner to test |
