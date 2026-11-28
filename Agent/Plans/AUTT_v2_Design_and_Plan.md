# AUTT v2 — fast, private, GUI-first transcription for Windows — Design & Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Each task's TDD steps (failing test → run → implement → run) are expanded when the task starts; this document fixes the decisions an implementer cannot make alone. **Never commit** — the owner commits.

**Goal:** `uv run autt` opens a pywebview window that shows live transcription within ~1–2 s of speaking and a one-click **Copy all** after Stop; `uv run autt --cli` keeps the terminal flow. Everything runs **offline by default**.

**Architecture:** One `TranscriptionSession` (capture thread + VAD segmenter + transcription worker) emits `partial` / `final` / `status` events. The GUI (pywebview + HTML/CSS/JS) and the CLI (Rich) are two thin consumers of the same events. Engines (Parakeet V3, faster-whisper, openai-whisper, OpenAI API) sit behind one `Engine` protocol; the model is preloaded in the background at app start. Network access is impossible except inside an explicit, user-initiated `allow_network(reason)` block.

**Tech Stack:** Python ≥3.12 (tested 3.14.2), pywebview (WebView2), onnx-asr + onnxruntime (Parakeet V3 int8), faster-whisper (CTranslate2), Silero VAD via onnxruntime (no torch), numpy, huggingface_hub, platformdirs, Rich + pynput (CLI), pytest, PowerShell 5.1+ (bootstrap).

**Target:** **Windows 10/11 only** in this version. Termux / Linux / macOS are a later version (notes at the end).

**Spec:** the owner's answers in the design conversation (engine dropdown + language hint, preload, partial text, no temp file/ffmpeg, Copy/Save after Stop, 3 themes, Languages tab, `Docs/` last, README, models outside git, skills in `.github/` + `Agent/Skills/`) plus the 2026-11-28 decisions below.

## Decisions locked (owner, 2026-11-28)

| # | Decision |
|---|---|
| 1 | Work happens on **`main`**. The owner does all commits; assistants never commit or push. |
| 2 | Platform: **Windows only** now. Termux/mobile is a later version. |
| 3 | **Offline by default, always.** The OpenAI API engine is optional, off until the owner/user adds a key and confirms. |
| 4 | openai-whisper (+ torch) is an **optional component** shown in the engine dropdown; selecting it asks for confirmation (with the size), then installs it from inside the app. The Info tab lists what is optional and how much space it takes. |
| 5 | Setup is automated by **`initialize.ps1`** (runs `uv sync`, `uv run autt setup`, `uv run autt doctor`, …). `initialize.sh` is deferred to the Linux/macOS/Termux version. |
| 6 | PR template + an AUTT docs-writing skill: **done** (see T0). |
| 7 | `.github/skills/` and `Agent/Skills/` stay byte-identical: **done**, enforced by `tests/test_skills_sync.py`. |
| 8 | Old flags: `--engine offline` → alias for `parakeet`; `--engine api` → alias for `openai-api`. |
| 9 | **One frontier model does all the work** (no cheaper implementer model). The hybrid split below was considered and not chosen. |
| 10 | **Capture & save-audio flow:** capture from any microphone *or* system-speaker (loopback) device until the user presses Stop; one round button (green ▶ → red ■, animated); after Stop a popup asks whether to save the audio into the repo's `Audio\` folder. See "Capture & save-audio flow". |

## Evidence this plan stands on (measured on i7-11850H, CPU only)

| Engine (CPU) | 2.5 s clip | 6.2 s | 14.2 s | Load |
|---|---|---|---|---|
| **openai-whisper small (current app)** | 4.19 s | 4.85 s | 6.49 s | 3.6 s + ~4.1 s imports, loaded *after Stop* |
| openai-whisper small, `language="en"` | 2.15 | 3.23 | 4.22 | – |
| faster-whisper small int8 | 1.6 | 1.7 | 2.1 | – |
| faster-whisper base int8 | 0.60 | 0.70 | 0.76 | – |
| **Parakeet V3 int8 (onnx-asr)** | **0.21** | **0.45** | **0.86** | 2.6 s (cached) |

**Optional-component size (measured in this repo's current `.venv`, uncompressed on disk):** torch 456 MB, llvmlite 116, sympy 25, numba 15, networkx 7, torchaudio/mpmath/tiktoken/whisper ≈ 2 each → **≈ 627 MB**, plus the Whisper model (`tiny` 72 MB … `small` 461 MB). `imageio-ffmpeg` (84 MB) is **not** needed once audio is passed from memory. Parakeet V3 int8 ≈ 670 MB; faster-whisper models 78 / 148 / 486 MB (tiny / base / small).

**This machine:** Windows PowerShell 5.1 (so scripts must be 5.1-compatible), ExecutionPolicy `RemoteSigned`, uv 0.10.11, winget 1.29, WebView2 runtime 158.0.4370.45 (found in `HKLM:\SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}`).

The six spikes (S1–S6, see **Spike results** below) have now measured the language-hint gain, torch-free VAD parity, the WebView2 clipboard, in-app extra install, local-folder model loading and partial-text latency. Still **not measured** (so not claimed): whether WebView2 child processes make outside connections (T15), behaviour on other PCs/CPUs, microphone-permission registry key (T10).

## Global Constraints

- **Windows 10/11 only.** Python `>=3.12`; the core install is **torch-free** (`uv sync` must not pull torch/torchaudio/numba).
- Audio inside the app is **16 kHz mono float32 in memory**; no temp WAV and no ffmpeg on the default path.
- **Offline by default.** Network is allowed only (a) for a model download or optional-component install the user clicked or ran (`autt setup`, `initialize.ps1`), and (b) for the optional OpenAI API engine. Every such call goes through `offline.allow_network("<reason>")`. Models are never committed; `Audio/` stays git-ignored; `.github/` and `Agent/` are **not** ignored.
- **No remote assets in the GUI** (fonts, scripts, images): the page ships with a Content-Security-Policy `default-src 'self'` and a test fails if `src/autt/gui/web/` contains an `http(s)://` URL.
- The OpenAI API engine is **never auto-selected**. It needs `OPENAI_API_KEY` (as today) **and** a per-session confirmation; while active the window shows a red **ONLINE – audio leaves this PC** badge. Offline mode shows a green **OFFLINE** badge.
- `uv run autt` → GUI. `uv run autt --cli` → terminal. GUI imports are lazy so `--cli` starts fast.
- Engine dropdown default **Parakeet V3**; faster-whisper, openai-whisper (optional component) and OpenAI API selectable. Language dropdown default **Auto**; disabled with an explanation when an engine ignores the hint.
- Three themes via CSS variables: `light`, `dark` (true black, default), `joker` (dark + neon green `#39FF14` / purple `#9D00FF` outlines). Existing `super-dark` settings migrate to `dark`. Body text contrast ≥ 4.5:1 in all three (checked by a test).
- Parakeet V3 is CC-BY-4.0: attribution shown in **About** and the README.
- Phase 1 excludes hotkey, auto-paste, overlay, tray, history, custom vocabulary, filler-word removal (all Phase 2).
- Scripts run by Windows PowerShell 5.1 must be **ASCII-only** (5.1 reads BOM-less files as ANSI) and must not use `&&`/`||`.
- Never commit; never run `sudo`/change system settings; installers ask before acting.

## Review Focus (failure modes the spec implies; each has a test in the owning task)

1. **First run: model missing, WebView2 missing, offline, or a download interrupted** → Start disabled with "Download model (≈670 MB)"; resumable; a half-written model is never loaded; a missing WebView2 gives a readable message and the `winget` command. (T4, T10, T11, T13)
2. **No mic, mic busy, Windows microphone permission denied, device unplugged mid-session** → readable error in the window and in `autt doctor` (with `ms-settings:privacy-microphone`); no crash, no hung thread. (T8, T9, T10)
3. **Stop with no speech / mid-word / while a partial is in flight** → final flush; empty result shows "No speech detected" and Copy stays disabled. (T9)
4. **Speaking >10 s without a pause** → forced cut at the lowest-probability frame of the last 2 s (hard cut if none) with a small overlap, no lost words at the seam. (T7)
5. **CPU slower than real time** → partials coalesce (latest wins), capture never drops frames, finals are never dropped. (T9)

## File structure (all under `src/autt/` unless noted)

| Path | Responsibility |
|---|---|
| `initialize.ps1` (repo root, new) | One-command Windows bootstrap (see "Setup"). |
| `main.py` (modify) | Dispatcher: GUI default, `--cli`, subcommands `setup`, `doctor`. Keeps `parse_args(argv)` testable. |
| `paths.py` (new) | `models_dir()` / `data_dir()` via platformdirs → `%LOCALAPPDATA%\AUTT\…`; `AUTT_MODELS_DIR` override. |
| `settings.py` (new) | `Settings` dataclass ⇄ JSON (engine, model, language, theme, device, `optional_extras`). Corrupt file → defaults. |
| `offline.py` (new) | `enforce()` sets `HF_HUB_OFFLINE=1`, `HF_HUB_DISABLE_TELEMETRY=1`, updates the already-imported `huggingface_hub.constants` (it reads the flag once at import — found in T2) and installs a **socket guard** (non-loopback `connect`/`connect_ex`/`getaddrinfo`/`gethostbyname` raise `NetworkBlocked`); `allow_network(reason)` context manager lifts it (re-entrant, restored even on error) and records the reason (shown in About). Limit: covers Python sockets only — WebView2/.NET traffic is checked by T15. |
| `languages.py` (new) | Language table: code, name, which engines cover it (feeds Languages tab and dropdown). |
| `engines/base.py` (new) | `Engine` protocol, `EngineInfo`, `EngineUnavailable`. |
| `engines/parakeet.py`, `faster_whisper.py`, `openai_whisper.py`, `openai_api.py` (new) | One adapter each. openai-whisper/API ported from `transcriber.py`; whisper models load from `models_dir()` (not `~/.cache/whisper`) so downloads are consent-gated. |
| `engines/registry.py` (new) | `available_engines()`, `get_engine(name)`, install hints for missing components. |
| `models.py` (new) | Model catalog (repo id, allow-patterns, size, licence), `is_downloaded`, `download(progress_cb)`. Uses `snapshot_download(local_dir=…)` so Windows needs no symlinks. |
| `components.py` (new) | Optional components catalog (`whisper-legacy`, `openai-api`, models): `status()`, `install()`, `remove()`, sizes for the Info tab. |
| `vad_onnx.py` (new) | Torch-free Silero VAD (`SileroOnnx.prob(frame512) -> float`). Replaces `vad.py`'s torch use. |
| `segmenter.py` (new) | Pure state machine: probabilities in → `start / audio / end` events out; force-cut + overlap. |
| `sources/` (new) | `AudioSource` protocol, `soundcard_source.py` (mic + WASAPI loopback "system" audio), a `FakeSource` for tests. `audio.py` keeps device enumeration. |
| `session.py` (new) | `TranscriptionSession`: capture thread, worker thread, latest-wins partials, queued finals, stop-flush. |
| `doctor.py` (new) | Environment checks with Windows fix commands (WebView2, mic permission, audio devices, models, offline status). |
| `gui/app.py`, `gui/api.py` (new) | Create the pywebview window; `Api` = JS→Python methods; Python→JS via `evaluate_js`. |
| `gui/web/index.html`, `app.js`, `style.css`, `themes.css` (new) | UI: **Transcribe, Languages, Info, About** tabs; 3 themes. |
| `transcriber.py`, `streaming.py` (remove after CLI is rewired) | Superseded by `engines/` + `session.py`. |
| `scripts/bench_latency.py`, `scripts/offline_proof.ps1` (new) | Latency harness (T14) and "prove it stays offline" check (T15). |
| `tests/…` (new/modify) | One test file per module. |
| `pyproject.toml` (modify) | Core deps, extras, `autt*` package discovery, web assets as package data. |
| `Docs/` (new, **last**) | Visual docs (Phase D), written with the `autt-docs-writing` skill. |

Packaging note: today `[tool.setuptools.packages.find] include = ["autt"]` would silently drop `autt.engines`, `autt.gui` etc. from a built wheel — T1 changes it to `autt*` and adds `package-data` for `gui/web/*`.

### Dependency layout (T1)

```toml
dependencies = [ "rich", "pynput", "numpy", "onnxruntime", "onnx-asr[hub]", "faster-whisper",
                 "huggingface_hub", "platformdirs", "soundcard>=0.4.6", "openai>=1.0.0", "pywebview" ]
[project.optional-dependencies]
whisper-legacy = ["openai-whisper"]    # pulls torch: ≈627 MB on disk (measured) + model
test = ["pytest"]
```

Removed from core: `silero-vad` (needs torch), `openai-whisper` (needs torch), `imageio-ffmpeg` (nothing needs it once audio stays in memory; the old mp3 export goes away — "Save audio" writes WAV). `openai` stays in core for simplicity (it makes no call on import; confirm in T15; size not measured).

## How the pieces talk

```mermaid
flowchart LR
    MIC["AudioSource<br/>32 ms frames"] --> CAP[Capture thread]
    CAP --> VAD[SileroOnnx + Segmenter]
    VAD -- "speech start/audio/end" --> CAP
    CAP -- "every ~1 s: snapshot of current sentence<br/>(latest wins)" --> Q1[(partial slot)]
    CAP -- "on pause: whole sentence<br/>(never dropped)" --> Q2[(final queue)]
    Q1 --> W["Worker thread<br/>Engine.transcribe"]
    Q2 --> W
    W -- "partial / final events" --> EV{{Event callback}}
    EV --> GUI["pywebview window<br/>grey partial, solid final"]
    EV --> CLI[Rich live view]
```

Model loading is a separate background task started at app launch (`status: loading → ready`), so nothing loads after Stop.

## Capture & save-audio flow (owner, 2026-11-28)

```mermaid
stateDiagram-v2
    [*] --> Loading: app opens
    Loading --> Ready: model loaded in background
    Ready --> Recording: click green ▶ (button morphs to red ■)
    Recording --> Recording: audio from the chosen mic or speaker is transcribed live
    Recording --> Finishing: click red ■ (or max time)
    Finishing --> Asking: last sentence finalised (~0.2-0.8 s)
    Asking --> Saved: popup "Save to Audio folder?" -> Save
    Asking --> Discarded: popup -> Don't save / Esc
    Saved --> Ready
    Discarded --> Ready
```

- **Sources:** every microphone and every speaker (WASAPI loopback, "what you hear") that `list_audio_devices()` reports is selectable. Capture never stops by itself while the button is red; only Stop (or the max-time limit) ends it.
- **Where audio goes:** frames are kept in memory while recording (≈1.9 MB/min at 16 kHz mono 16-bit). Nothing is written to disk until the user answers *Save* — the old `.tmp` safety copy and the ffmpeg/mp3 step are gone (the trade-off: a hard crash mid-recording loses that recording).
- **`audio_dir()`** (in `paths.py`): `AUTT_AUDIO_DIR` if set → else `<repo root>\Audio` when running from a source checkout (the folder containing `pyproject.toml` next to `src\`; displayed as `AUTT/Audio` and git-ignored) → else `%LOCALAPPDATA%\AUTT\Audio` for an installed wheel.
- **Saved format:** 16 kHz mono 16-bit **WAV** — exactly the audio the engine heard, a fraction of the 48 kHz stereo size. The old mp3 export needed ffmpeg and is dropped (WAV was already the old fallback).

## Setup & models (answers "what does `uv sync` do?")

| Thing | Handled by | How |
|---|---|---|
| Python packages (onnxruntime, faster-whisper, pywebview, …) | **uv** | `uv sync` |
| Optional torch + openai-whisper | **uv extra**, triggered from the app | Engine dropdown → confirm (shows ≈627 MB) → `uv sync --extra whisper-legacy` (T12); or `initialize.ps1 -WithWhisperLegacy` |
| Models (Parakeet ≈670 MB int8-only, faster-whisper 78–486 MB) | **AUTT** | Info tab button, or `uv run autt setup [--model parakeet-v3] [--yes]`; stored in `%LOCALAPPDATA%\AUTT\models` (override `AUTT_MODELS_DIR`) |
| Silero VAD (1.2 MB) | ships inside `faster-whisper` | nothing to download |
| WebView2 runtime | **the OS / winget** | `initialize.ps1` detects it and offers `winget install --id Microsoft.EdgeWebView2Runtime -e` |

`uv sync` cannot run post-install steps, so the "program overseen by uv" is **`initialize.ps1`**, which calls uv.

### `initialize.ps1` (T13)

```powershell
powershell -ExecutionPolicy Bypass -File .\initialize.ps1 [-Yes] [-SkipModels] [-WithWhisperLegacy] [-DryRun]
```

`-ExecutionPolicy Bypass` applies to that one process only; nothing permanent changes. Steps — each is *check → ask before fixing → verify*, and the script is idempotent:

1. Confirm Windows + PowerShell ≥5.1.
2. `uv` on PATH? If not: offer `winget install --id astral-sh.uv -e`; otherwise print the manual link (no pipe-to-shell).
3. WebView2 runtime present (registry key above)? If not: offer the winget install.
4. `uv sync` (adds `--extra whisper-legacy` when requested or when `settings.optional_extras` contains it). uv fetches a suitable Python if none is installed.
5. `uv run autt setup` — shows "Parakeet V3 int8, ≈670 MB, needs internet once" and asks (skip with `-SkipModels`, assume yes with `-Yes`).
6. `uv run autt doctor` — prints a pass/fail table; the script's exit code reflects it.
7. Print `Run: uv run autt`.

`-DryRun` prints every step without changing anything (this is what the tests exercise). A transcript goes to `%LOCALAPPDATA%\AUTT\logs\initialize.log`.

## Phase 0 — Spikes (throwaway, outside the repo; each answers one yes/no)

| # | Question | Pass criterion | If it fails |
|---|---|---|---|
| S1 | Can `silero_vad_v6.onnx` via onnxruntime replace torch Silero? | Speech segments on the 3 clips agree within ±100 ms | Use onnx-asr `load_vad`, or keep `silero-vad` as an optional component |
| S2 | Does a pywebview window open here on Python 3.14, JS↔Python work both ways, and does `navigator.clipboard.writeText` work in WebView2? | Both calls round-trip; clipboard text readable | Copy via Python (`pyperclip`/`clip.exe`) as primary |
| S3 | Does a language hint make faster-whisper / Parakeet faster? | ≥10 % lower latency with a hint | Disable the dropdown for that engine (UI says "auto-detected") |
| S4 | Does the 1 s partial cadence keep up on the 14 s clip? | Worker idle gap ≥0 with coalescing; no growth in lag | Cadence 1.5 s or cap segments at 10 s |
| S5 | Can the running app install an extra with `uv sync --extra whisper-legacy` (file locks on `.venv\Scripts\autt.exe`/DLLs, `uv sync` removing extras on the next plain sync)? | Install succeeds while the window is open and survives `uv run autt` | Fallback: app closes → `initialize.ps1 -WithWhisperLegacy` → relaunch; record the extra in `settings.optional_extras` so re-syncs keep it |
| S6 | Does `onnx_asr.load_model(..., path=<our models dir>)` load with `HF_HUB_OFFLINE=1`, and does `snapshot_download(local_dir=…)` work on Windows without symlinks? | Loads with the network disabled | Adjust the loader / copy files into the expected layout |

All six were approved by the owner (including the visible S2 window) and **run on 2026-11-28**. Scripts live in the session folder (`files\spikes\`), not in the repo; the throwaway venv, model copies and HF cache were deleted afterwards.

### Spike results (this PC: i7-11850H, CPU only, Windows 11, Python 3.14.2)

| # | Verdict | Evidence (measured) |
|---|---|---|
| S1 | **PASS** | `faster_whisper/assets/silero_vad_v6.onnx` through onnxruntime, streamed in 1/3/885-frame chunks, gives the same 8 speech segments as torch Silero on a 28.3 s test clip (3 TTS clips + pauses + low noise). Worst boundary difference **64 ms** (bar: 100 ms). Cost 0.2–0.4 % of real time. Per-frame probabilities differ from torch at segment edges (24 of 885 frames flip across 0.5) because faster-whisper ships a different export; a control run of the silero-vad package's own ONNX file through the same wrapper matched torch to 1e-6, so the wrapper is correct. Use `faster_whisper.utils.get_assets_path()`; **no `silero-vad`, no torch.** |
| S2 | **PASS** | pywebview 6.2.1 + pythonnet 3.2.1 open on Python 3.14.2 with `gui="edgechromium"`; open → auto-close in 3.9 s. `pywebview.api.add(2, 40)` → 42 (JS→Py). `evaluate_js` Py→JS: 20 calls in 13–17 ms. A local file is served from `http://127.0.0.1:<random port>` and `window.isSecureContext` is **true**; `navigator.clipboard.writeText` worked (read back with `Get-Clipboard`). The Python fallback (`ctypes` + `CF_UNICODETEXT`, with 64-bit-safe `argtypes`) round-tripped ASCII, Tamil/Japanese/emoji and a 5 KB payload. Note: `evaluate_js` does not await a Promise (returns `{}`): poll a result variable. |
| S3 | **PASS for faster-whisper, N/A for Parakeet** | Language hint (`language="en"` vs auto), median of 5, same text in all cases: **base** 1.28→0.61 s, 1.25→0.74, 2.03→1.26 (**−52 / −41 / −38 %**); **small** 4.18→2.12, 4.58→2.23, 4.42→2.90 (**−49 / −51 / −34 %**). Auto-detect costs ~0.5 s (base) to ~2 s (small) per call. Parakeet accepts `language=` but ignores it (0.149 s vs 0.145 s). |
| S4 | **PASS (with 3 design changes)** | Real-time simulation, Parakeet, VAD lock after 0.6 s pause, partial cadence 1.0 s, latest-wins worker. **Run 2 (pre-roll 0.4 s):** partial text lag after the audio it covers **p50 0.19 s, p95 0.45 s, max 0.53 s**; stop while speaking → final text in **0.18 s** (2.3 s open segment); nonstop 10.6 s speech: p50 0.36 s, max 0.56 s, stop→final 0.10 s; word similarity vs transcribing the whole clips 0.991 / 1.000. **Run 1 (pre-roll 0.2 s, machine busier):** p50 0.40 s, p95 1.06 s, max 1.30 s — slower, still < 2 s. Inference time vs audio length (Parakeet): 0.09 s @1 s, 0.25 @6, 0.37 @10, 0.46 @12, **0.94 @14**. Changes: (1) **pre-roll ≥ 0.4 s** — starting a segment inside the first phoneme garbles the first word ("Ple send me…", "Please me…"), starting ≥0.1 s before it does not; (2) **segment cap 10 s**, not 15 (inference cliff after ~12 s); (3) padding audio to fixed lengths is **rejected** — it changed the text in 11 of 20 cases and onnxruntime's cold-shape cost is only ~+10 %. Open: the lock's text lags 0.29–0.62 s after the decision (non-preemptive worker; max 1.84 s in run 1) → T9 starts a tentative final transcription as soon as a pause reaches ~0.3 s and just commits it at 0.6 s (to be measured in T14). |
| S5 | **PASS** | Throwaway project (setuptools, console script, `onnxruntime`, extra `legacy=["openai-whisper"]`), app started with `uv run s5` holding `s5.exe` + `python.exe` + onnxruntime DLLs. `uv sync --extra legacy` **while it runs**: exit 0, 52 s cold (14 packages, torch 120.9 MiB) / 5 s warm, no lock error, project **not** reinstalled; venv 98 → 766 MB. The same running process then did `importlib.invalidate_caches(); import whisper, torch` OK (torch 2.15.0+cpu) — **no restart needed**. A **plain `uv sync` removes the extra** (exact sync) — **plain `uv run` keeps it** (inexact). `uv sync` (remove) with torch loaded in the app also exited 0 and the app survived on this PC; do not rely on that on other builds → still tell the user to restart after Remove. Not tested: `uv pip install` variant, running outside a uv project. |
| S6 | **PASS** | `snapshot_download(local_dir=…, allow_patterns=[config.json, vocab.txt, nemo128.onnx, encoder-model.int8.onnx, decoder_joint-model.int8.onnx])` → real files (no symlinks), **670.6 MB**, 3 min 12 s on this connection (a small `.cache\huggingface` metadata folder is created inside it). `onnx_asr.load_model("nemo-parakeet-tdt-0.6b-v3", path=<folder>, quantization="int8")` loaded in 3.07 s with `HF_HUB_OFFLINE=1` and **every socket call blocked: 0 connection attempts** during load + 3 transcriptions. `faster_whisper.WhisperModel(<folder>, compute_type="int8")` also loads from a plain folder (base 0.39 s, small 1.97 s). Repo sizes: faster-whisper base 148 MB, small 486 MB. |

**Design changes caused by the spikes** (applied to the tasks below): Parakeet engine reports `supports_language_hint=False` (dropdown disabled with a note); faster-whisper "Auto" detects once on the first locked segment then pins the language for the session; VAD comes from faster-whisper's bundled ONNX; Copy tries the JS clipboard then falls back to a Python API; `initialize.ps1` and the Info tab re-add `--extra whisper-legacy` whenever `settings.optional_extras` lists it (otherwise the next plain `uv sync` silently removes it); the connection sampler in T15 must ignore the pywebview loopback server (`127.0.0.1:<random port>`).

## Tasks

### T0 Repo hygiene — **DONE (2026-11-28)**
`.github/skills/` + `Agent/Skills/` (13 skills incl. `autt-docs-writing`), `.github/PULL_REQUEST_TEMPLATE.md`, `.gitattributes`, `tests/test_skills_sync.py` (red → green shown), `THIRD_PARTY_NOTICES.md`.

### T1 Packaging skeleton — **DONE (2026-11-28)**
**Files:** modify `pyproject.toml`; create `src/autt/__main__.py`; test `tests/test_packaging.py`.
**Produces:** deps/extras above, `autt*` discovery, `package-data`. **Verify:** `uv sync` leaves no `torch` in `uv pip list`; `uv build` wheel lists `autt/engines/*` and `autt/gui/web/*`.

### T2 Paths, settings, offline guard — **DONE (2026-11-28)** (plus `languages.py`; the guard also blocks Python sockets, not WebView2 traffic)
**Files:** `paths.py`, `settings.py`, `offline.py`; tests `tests/test_settings.py`, `tests/test_offline.py`.
**Produces:** `models_dir() -> Path` (honours `AUTT_MODELS_DIR`), `audio_dir() -> Path` (the recordings folder — see "Capture & save-audio flow"), `Settings.load() -> Settings`, `Settings.save()`, `enforce() -> None`, `allow_network(reason: str)` context manager.
**Tests:** settings round-trip; corrupt JSON → defaults; unknown keys ignored; `enforce()` sets the env vars; inside `allow_network` they are lifted and restored afterwards **even if the body raises**; the reason is recorded.

### T3 Engine protocol, registry, languages — **DONE (2026-11-28)**
**Files:** `engines/base.py`, `engines/registry.py`, `languages.py`; test `tests/test_engines_registry.py`.
**Produces:**
```python
class Engine(Protocol):
    name: str
    supports_language_hint: bool
    def load(self, progress: Callable[[str], None] | None = None) -> None: ...
    def transcribe(self, audio: np.ndarray, language: str | None = None) -> str: ...  # 16 kHz mono float32
    def close(self) -> None: ...
def available_engines() -> list[EngineInfo]   # name, installed: bool, size_mb: int | None, online: bool, hint: str
```
**Tests:** a missing component yields `installed=False` plus its install hint; unknown engine → `EngineUnavailable`; `openai-api` has `online=True`, all others `False`.

### T4 Model catalog & download — **DONE (2026-11-28)**
Real download verified: `uv run autt setup --yes` fetched the Parakeet int8 files (exact Hub sizes, 671 MB), progress reached the callback (hf-xet included), no `.partial`/`.cache` left, re-run says "Nothing to do". The `setup` command lives in `setup_cmd.py` (`--list`, `--model`, `--yes`).
**Files:** `models.py`; modify `main.py` (`setup` subcommand); test `tests/test_models.py`.
**Produces:** `catalog() -> list[ModelSpec]`, `is_downloaded(spec) -> bool`, `download(spec, progress: Callable[[float, str], None]) -> Path`. Parakeet uses `allow_patterns=["config.json","vocab.txt","nemo128.onnx","encoder-model.int8.onnx","decoder_joint-model.int8.onnx"]` (**int8 only, 670.6 MB, verified in S6**) with `snapshot_download(local_dir=…)` — real files, no symlinks; download into a temp dir then atomic rename; runs inside `allow_network("download <model>")`. **Tests:** interrupted download is not reported as downloaded (**Review Focus 1**); patterns exclude fp32 files; no network access outside `allow_network` (fake downloader asserts the env flag).

### T5 Parakeet + faster-whisper engines — **DONE (2026-11-28)**
Verified with the real models and the socket guard on: Parakeet 0.21 / 0.36 / 0.77 s on the 2.5 / 6.2 / 14.2 s clips, all 3 transcribed exactly; faster-whisper small 2.2–2.8 s. Findings: (1) **faster-whisper costs ~2 s per call whatever the clip length** (Whisper's encoder always processes a 30 s window), so live partials on it update about every 2 s (latest-wins keeps it correct); (2) `cpu_threads` 4→12 changes ≤7 % — not worth tuning; (3) **Parakeet hallucinates on pure noise ("Yeah." on 1 s of noise)**, so only VAD-confirmed speech may reach an engine (T7/T9); (4) the raw library crashes on 1 sample (`IndexError`), warns on 0 samples and rejects int16 — the adapters guard all three (`< 0.1 s → ""`, non-float → `TypeError`). `Engine.start_session()` was added to the protocol (faster-whisper forgets its pinned language). `get_engine(name, model_id=…)` selects the model; `models.spec_for(engine, model_id)` refuses another engine's model.
**Files:** `engines/parakeet.py`, `engines/faster_whisper.py`; tests with a `slow` marker (skipped when the model is absent).
**Behaviour:** transcribe from a numpy array directly; Parakeet loads with `onnx_asr.load_model("nemo-parakeet-tdt-0.6b-v3", path=<models_dir>\parakeet-v3-int8, quantization="int8")` and has `supports_language_hint=False` (S3: kwarg ignored); faster-whisper loads `WhisperModel(<folder>, device="cpu", compute_type="int8")`, uses `beam_size=1`, `vad_filter=False` (our VAD already segmented), `condition_on_previous_text=False`, and passes `language=` when set — **with "Auto" it detects once on the first locked segment and then pins that language for the session** (auto-detect on every call costs +0.5 s base / +2 s small, S3). Both load with `HF_HUB_OFFLINE=1`. Never pad audio to fixed lengths (S4: changes the text). **Verify:** the 3 reference clips transcribe correctly and the latency table is reproduced.

### T6 openai-whisper + OpenAI API engines — **DONE (2026-11-28)**
openai-whisper weights are not on the Hub, so the catalog gained **URL + SHA-256 model specs** (`openai-whisper-small` 483,617,219 B, `-base` 145,262,807 B, official host `openaipublic.azureedge.net`). They are fetched by the same explicit `autt setup` / in-app step as every other model — **`load()` never downloads**. Real run: `base.pt` downloaded with the checksum verified, then transcribed the reference clip **with torch installed temporarily, no ffmpeg on PATH, guard on**. URL downloads restart a file rather than resume it. The API engine needs `confirm_online()` (once per app run) and an `OPENAI_API_KEY` environment variable (never written to a file); the request runs inside `allow_network("OpenAI API …")` — note the guard is process-wide while that call is in flight; errors become `TranscriptionError` with the key redacted. `uv run` syncs *inexactly* (extras stay installed); only `uv sync` drops them.
Original brief: **Files:** `engines/openai_whisper.py`, `engines/openai_api.py`. Port from `transcriber.py`; whisper accepts the numpy array directly (no temp WAV), loads with `download_root=models_dir()`; the API engine runs inside `allow_network("OpenAI API")` and refuses to run without the per-session confirmation flag. **Tests:** the existing tests still pass; the API engine uses an injected fake client; it raises if the confirmation flag is missing.

### T7 Torch-free VAD + segmenter — **DONE (2026-11-28)**
**As built.** `vad_onnx.py`: `StreamVAD.feed(audio) -> probs` keeps leftover samples between calls (chunk size never changes the answer — tested for 100–4097-sample chunks), refuses non-float audio, caches one 1-thread onnxruntime session, and finds the model file with `importlib.util.find_spec("faster_whisper")` rather than importing that slow package. `segmenter.py`: keyword-only `Segmenter(start_prob=0.5, end_prob=0.35, end_silence_s=0.6, preroll_s=0.4, tail_s=0.3, min_speech_s=0.25, max_segment_s=10, overlap_s=0.3, soft_cap_s=6, soft_dip_s=0.2)`; `feed(prob, frame) -> list[SegEvent]` with **`kind ∈ {start, end, discard}`** (the planned `audio` kind was dropped: the session asks `open_audio()` for the growing segment instead); `SegEvent` carries `segment_id`, `reason ∈ {pause, flush, cap}`, `audio` (on `end`) and `start_sample`/`end_sample` on the recording's timeline. Extras the session needs: `open_audio()` (a copy), `speech_s` (seconds of real speech in the open segment — do not run a partial on a blip), `quiet_for_s` (to start the tentative lock at ~0.3 s), `flush()` (Stop), `reset()`.
**Rules.** Pre-roll is a ring of the last 0.4 s that is always kept up to date, so it is right even straight after a pause. A pause ends the segment at 19 quiet frames (0.608 s) and keeps only a 0.3 s tail. A segment that clears fewer than 0.25 s of speech becomes `discard`. At 10 s the segment is cut hard and the next one is seeded with the last 0.3 s (no sample lost, ≤ 10 s each); from 6 s on, a ≥ 0.2 s dip splits it there instead, halving the dip so nothing is repeated or cut. A segment that continues a split one is kept for any new speech (dropping a final syllable is worse than transcribing a 0.1 s sliver).
**Verified.** 24 new tests (164 passed, 1 skipped overall); a mutation check on 12 settings leaves no survivor (`max_segment_s` first survived and the cap test was tightened); a random-conversation property test checks every speech frame lands in some segment and every `start` gets an `end`/`discard`. With the **real VAD on the real clips** the segments were `0.83–3.04 s (pause)` and `4.74–10.56 s (cap)`, and Parakeet transcribed both in full. **Finding:** the 6.2 s clip is past the soft cap, so the dip at its sentence end closed it with `cap` ~0.4 s sooner than the 0.6 s pause would, leaving an empty continuation that is then discarded — the lock comes earlier, nothing is lost, and the `start` of such a segment has `speech_s == 0` (the UI must show nothing for it). Also: the synthetic TTS clips carry silent padding (audible 0.20–1.71 s of 2.49 s and 0.13–5.38 s of 6.16 s), so tests compare against the audible range.
**Files:** `vad_onnx.py`, `segmenter.py`; tests `tests/test_segmenter.py`, `tests/test_vad_onnx.py`, shared helper `tests/helpers.py`.
Original brief — **Produces:** `StreamVAD.feed(audio) -> np.ndarray` (per-512-sample probabilities; onnxruntime on the `silero_vad_v6.onnx` that ships in faster-whisper, 64-sample context and `h`/`c` state carried between calls, input `(n, 576)` — proven in S1); `Segmenter(…)`; `feed(prob: float, frame: np.ndarray) -> list[SegEvent]`.
**Tests (pure, no audio hardware):** a pause ends a segment after 0.6 s; **pre-roll (0.4 s) is included — a segment never starts inside the first phoneme** (S4: 0.2 s lost "Please"); a 40 s continuous run is cut at 10 s with the 0.3 s overlap and every sample covered (**Review Focus 4**); the ONNX VAD agrees with stored reference probabilities within the S1 tolerance (segments ±100 ms).

### T8 Audio sources (Windows) — **DONE (2026-11-28)**
**As built.** `sources/` has `base.py` (`AudioSource` protocol: `label`, `frames()`, `close()`; `AudioUnavailable`), `fake.py` (`FakeSource(audio, pace_s=…, fail_after_frames=…)` for tests) and `soundcard_source.py` (`SoundcardSource(device=None, kind="microphone", retry_delay_s=0.3)`); `recordings.py` has `to_int16` and `save_wav` (writes `.AUTT_Audio_<ts>.<pid>.part`, renames to `AUTT_Audio_%Y%m%d-%H%M%S.wav`, adds `_2`, `_3` … so nothing is ever overwritten; refuses empty or non-int16 audio). `audio.py` was left untouched (its `resolve_capture_device` is reused).
**Finding 1 — Windows does the resampling.** soundcard's WASAPI recorder sets the auto-convert flags, so `mic.recorder(samplerate=16000, channels=1)` delivers 16 kHz mono and AUTT has **no resampler** of its own. Frames come out as `(512,) float32` copies at real-time pace (85–91 frames in 3 s); the first frame arrives after 0.13–0.31 s; `close()` stops capture in 7–30 ms; capture works from a worker thread.
**Finding 2 — Windows can reset a device mid-recording.** One run of the laptop microphone array died after 2 s with `0x88890004` (`AUDCLNT_E_DEVICE_INVALIDATED`). Worse, my first version then raised a second error while releasing the dead device, and that hid the real cause behind “Could not open the microphone”. Now: release errors are swallowed; the source **reopens the device up to 3 times** (`reopened` counts successes; the counter resets after ~1 s of stable audio so a flapping device cannot loop forever); only then does it raise `AudioUnavailable("… stopped delivering sound: <cause in words>. I tried to reconnect 3 times …")`. `explain()` turns the Windows codes (`0x88890004`, `0x8889000a`, `0x88890008`, `0x80070005`) into plain sentences; unknown errors keep their own text. The seconds lost during a reset are simply missing from the recording. **T9 must keep the audio captured so far when the source fails.**
**Finding 3 — real devices.** *Speaker loopback:* the synthetic clip played through the speakers came back at −5.8 dBFS peak and Parakeet returned exactly `'Please send me the report today.'` (0.11 s). *Microphone (the owner speaking):* no reset in this run (`reopened=0`); speech peaked at −3.6 dBFS (rms −20.9 dBFS), the VAD reached 0.97, and three segments were transcribed in 0.09–0.13 s each, so **no gain/normalisation step is needed**. The array applies its own noise gate: between words it outputs near-digital silence (−90 to −120 dBFS), which is why the earlier “near-silence” run held nothing. A native 48 kHz capture of the same device returned **four identical channels**, so the mono mix cannot lose a channel (its level in that probe was ambient-only, so it says nothing about speech). The microphone privacy-switch registry keys (`CapabilityAccessManager\ConsentStore\microphone`) are readable and are what `autt doctor` will check in T10.
**Verified.** 25 new tests (189 passed, 1 skipped overall) including the reset/reopen, give-up, release-error and error-code cases.
Original brief — **Files:** `sources/base.py`, `sources/soundcard_source.py`, `sources/fake.py`; modify `audio.py` minimally.
**Produces:** `AudioSource.frames() -> Iterator[np.ndarray]` (512 samples @16 kHz), `.close()`; microphone **and** WASAPI-loopback "system" (speaker) capture as today — the input dropdown lists every device `list_audio_devices()` finds. `recordings.py`: `save_wav(samples_int16, audio_dir, timestamp) -> Path` (16 kHz mono 16-bit WAV, written to a temp name then renamed, never overwrites). **Tests:** `FakeSource`; mic busy/missing raises `AudioUnavailable` with a message (**Review Focus 2**); `save_wav` round-trips through `wave`, creates the folder, and does not overwrite an existing file.

### T9 TranscriptionSession — **DONE (2026-11-28)**
**As built.** `session.py`: `Event(kind, segment=0, text="")` with `kind ∈ status|partial|final|error|stopped`; `TranscriptionSession(source, engine, language, on_event, *, partial_interval_s=1.0, max_seconds=3600, vad=None, segmenter=None)` with `start()`, `stop() -> transcript`, `recording() -> int16 array` and the `elapsed_s` property; `merge_overlap(previous, new, max_words=3)`. With no `vad` the constructor calls `model_path()` so a missing VAD file fails at once, not mid-recording.
**Two threads, one rule.** The **capture thread** only reads frames, keeps every sample (int16), runs VAD + segmenter and *enqueues* jobs — it never waits for an engine, so capture keeps going while the engine is slow. A **single engine thread** makes every engine call **and every `on_event` call**, so events can never overtake each other and the UI sees one ordered stream. A priority queue (`lock`, `tentative`, `commit`, `notice`, `clear`, `stop`) always beats the latest-wins partial slot, which is served only when the queue is empty.
**Rules.** Every segment that ends gets exactly one `final` — possibly empty (an empty `final` means "clear the grey text"; it follows an `error`). A discarded blip sends `clear`, which emits `partial ""` only if grey text was already shown for it. **Partials** are scheduled in *audio time* (not wall time, so a stalled laptop cannot burst): when the open segment grew ≥ 1.0 s since the last preview, holds ≥ 0.25 s of real speech and the speaker is not yet paused (< 0.3 s quiet); identical text is not re-sent; a partial for a segment that already closed is dropped. **Tentative lock:** once per pause, at 0.3 s quiet, the open audio is transcribed early; at the segmenter's `end` the key `(segment_id, len(audio))` is matched — result ready → `commit` with **no second engine call**; call still in flight → the job is promoted and locked the moment it returns; otherwise a normal `lock`. Speech resuming re-arms it. **Overlap merge:** a hard 10 s cut carries 0.3 s of the previous audio, so the first ≤ 3 words that repeat the previous final's tail are removed; a soft-cap dip split has no overlap, so a real repeat ("no, no, no") is kept.
**Failures.** `AudioUnavailable` → `error` with its own sentence; anything else → "The recording stopped unexpectedly: …". The open sentence is flushed, `stopped(text)` is emitted automatically, **the audio captured so far is kept**, and a later `stop()` is harmless. A lock failure → `error` + empty `final`; partial failures are only logged. `max_seconds` → a `status` containing "limit", then a normal end. An `on_event` handler that raises is logged and swallowed. A second `start()` raises `RuntimeError`.
**Verified.** `tests/test_session.py`: 31 fast tests + 1 slow (real VAD + real Parakeet, end to end); 221 passed, 1 skipped overall. Tests use an energy `FakeVAD` and a `FakeEngine` whose "transcript" is chosen by the audio's dominant frequency, so they check *which audio* reached the engine, not just that something did. **Mutation check:** 15 in-memory mutants (a stale partial emitted, no coalescing, wrong key match, overlap merge off, lock priority removed, …) — the first run left 5 survivors, 4 tests were added/strengthened, **then 15/15 were killed**. **Flakiness:** 12 repeats and 8 more on a quiet machine, plus 3 runs with 16 busy-loop processes saturating the CPU — all passed.
**Real latency** (real VAD + real Parakeet, a speech clip fed at real-time pace, no devices): first grey text **+0.82–0.85 s** after speech began; short clip ("Please send me the report today.") locked **+0.79 s** after speech ended; medium clip (5.3 s of speech) locked **+1.37 s** after speech ended; Stop 0.15 s after the last word → everything locked in **0.36 s**; Stop mid-sentence → **0.24 s**, text kept in full. Grey text sometimes shows small intermediate errors ("…a little bit of a little bit…") before settling — the final is always right. **Finding (for T14):** the +1.37 s on longer sentences is the single engine thread finishing a ~1 s preview on the growing ~5 s audio before it can start the tentative lock; a rule "no new preview once the speaker has paused" was tried and changed nothing (the preview was already running when the pause began), so it was reverted. Candidates left for T14: cap the audio length given to a preview (the last ~4 s), or let the lock jump ahead of a running preview (needs an engine that can be interrupted — Parakeet cannot).
**Files:** `session.py`; tests `tests/test_session.py` with `FakeEngine` + `FakeSource`.
**Original brief — Produces:**
```python
@dataclass
class Event: kind: Literal["status","partial","final","error","stopped"]; segment: int; text: str
class TranscriptionSession:
    def __init__(self, source, engine, language, on_event, partial_interval_s=1.0): ...
    def start(self) -> None
    def stop(self) -> str   # full transcript after the last final
    def recording(self) -> np.ndarray   # every captured sample (int16, 16 kHz mono) for the save-audio popup
```
Capture runs **until `stop()` is called** (or `max_seconds`, default 3600 in the GUI); the session keeps the samples in memory (≈1.9 MB per minute) so the popup can offer to save them.
**Tests:** event order partial→final per segment; with an engine that sleeps 2 s, capture keeps consuming frames and partials coalesce (**Review Focus 5**); stop with no speech → `stopped("")` (**Review Focus 3**); stop while a partial is in flight → that segment's final still arrives; stale partials of a finished segment are dropped.
**Design (from S4):** one worker thread, never two engine calls at once; lock jobs take priority over partials; a partial starts only if ≥ 1.0 s passed since the last one started **and** the open segment grew by ≥ 0.25 s (latest-wins, no queue of partials); the final is requested as a *tentative* transcription once a pause reaches ~0.3 s and is committed at 0.6 s if no speech resumed (hides the 0.3–0.6 s lock lag measured in S4; confirm the gain in T14).

### T10 CLI rewire, dispatcher, doctor — **DONE (2026-11-29)**
**As built.** `main()` calls `offline.enforce()` before anything else, so every mode starts offline. `autt doctor --engine [NAME] [--wav FILE]` also loads an engine and times one transcription (1 s of silence without `--wav`). The microphone-permission key was verified on this PC (`allowed`). **Finding (T17):** the package check used `importlib.util.find_spec`, which only proves the files exist. A packaged app that lacked onnx-asr's metadata got `[OK]` and then failed to load Parakeet. The doctor now really imports each package (1.5 s for all 11). `[MISSING]` means not installed; `[FAILED] Package: X: <reason>` means installed but broken. The test `test_doctor_imports_each_package_and_reports_one_that_is_present_but_broken` fails with the old code.
**Files:** modify `main.py`; create `doctor.py`; remove `transcriber.py`/`streaming.py` once nothing imports them.
**Behaviour:** `autt` → GUI; `autt --cli …` → Rich flow on top of `TranscriptionSession`; `--engine` accepts `parakeet|faster-whisper|openai-whisper|openai-api` (`offline`/`api` kept as aliases); `autt doctor` checks Python, packages, WebView2 (registry), microphone permission (`HKCU\Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone`, to be verified on this PC), audio devices, models, and prints "Mode: OFFLINE"; `autt setup [--model …] [--yes]`. **Tests:** `parse_args` for each form; GUI import is not triggered by `--cli`; doctor output with injected probes.

### T11 GUI (apply `frontend-design` before coding; apply `autt-docs-writing` wording to in-app help) — **BUILT (2026-11-29); the owner checks the window**
**As built.** Code and `Api` tests are done, and the full suite passes. A window opened by the agent started minimized and could not be restored, so the owner checks the real window (`uv run autt`). Also added: a **⋯ (More options)** menu with **Build app…** (see T17), shown only when running from source.
**Owner's UI update (2026-11-29).** Dark is the default and replaces the name Super dark. Light and Dark have brighter play/stop fills with contrasting glyphs. The Docs tab is a bundled, offline introduction (the extended Phase D documentation still follows later). About, Docs and the save prompt use short AUTT-relative labels with storage-location notes. Folder buttons continue to resolve actual paths in Python, including environment overrides and packaged-app locations.
**UI update verification.** Runtime/build path audit found no machine-specific filesystem literals; the old personal-path example in this plan was removed. Tests cover relocated project/user folders, custom overrides, packaged mode and old theme settings. Full suite: 302 passed, 2 skipped; final affected-file recheck: 49 passed, 1 skipped; six DOM behavior checks passed. Browser checks used simulated audio: both themes changed from play to stop and back, folder actions sent the right kinds, Docs keyboard/anchor navigation worked, and the 560-pixel layout had no horizontal overflow. The refreshed standalone build took 48 s; all four packaged web assets matched the source hashes and frozen doctor transcribed the test WAV successfully. Native-window and microphone checks remain deferred.
**Files:** `gui/app.py`, `gui/api.py`, `gui/web/{index.html,app.js,style.css,themes.css}`; tests for `Api` with a fake window; `tests/test_themes.py` (contrast ≥ 4.5:1 per theme); `tests/test_web_assets_offline.py` (no `http(s)://`, CSP present).
**Screen:** header (engine ▾, language ▾, input ▾, theme ▾, status chip, OFFLINE/ONLINE badge) · **one round record button** · live pane (final text solid, current sentence grey) · after Stop: **Copy all**, **Save transcript**, **Save audio (WAV)**.
**Record button (owner, 2026-11-28):** a circle with a **green ▶** that, when clicked, **morphs smoothly into a red ■** while recording; clicking it again stops. Built as one element: the glyph is a `clip-path: polygon()` with the same number of points for ▶ and ■ so it can transition, the fill cross-fades green → red, and a soft pulse ring runs only while recording. `aria-pressed` + `aria-label` ("Start recording" / "Stop recording"); disabled with a progress ring while the model loads; `prefers-reduced-motion` turns the animation into an instant swap (tested by a CSS assertion).
**Save-audio popup (owner, 2026-11-28):** when Stop is pressed and audio was captured, an in-page modal asks **"Save this recording to the `Audio` folder?"** with *Save* / *Don't save*. *Save* writes `AUTT_Audio_<YYYYMMDD-HHMMSS>.wav` to `audio_dir()` and shows the path; *Don't save* discards the samples from memory. The **Save audio (WAV)** button stays available afterwards until the next recording starts. The modal traps focus, closes on Esc (= Don't save), and is not shown if nothing was captured.
**Tabs:** **Transcribe** · **Languages** (engine → coverage matrix; Tamil/Hindi → Whisper) · **Info** (table: component · required/optional · size on disk · needs internet? · status · Install/Remove; plain-language note that every optional item is off until clicked; the openai-whisper row says "≈627 MB of libraries + model, runs offline afterwards") · **About** (licences, Parakeet CC-BY-4.0, last online action).
**Behaviour:** model preload on launch; Start disabled until `ready` or while the model is missing; selecting an uninstalled engine in the dropdown opens the confirm dialog (T12) instead of selecting it; Copy tries `navigator.clipboard.writeText` first (works in WebView2: S2) and falls back to `Api.copy_text()` (ctypes `CF_UNICODETEXT`, 64-bit-safe `argtypes`, Unicode-safe: S2) if it throws; the language dropdown is disabled with a note for engines whose `supports_language_hint` is false; the page is served from pywebview's loopback server (secure context, S2) and `evaluate_js` is used fire-and-forget (it does not await Promises). **Opening the window for checks needs your approval each time.**

### T12 Optional components (in-app install / remove)
**Files:** `components.py`; tests `tests/test_components.py`.
**Produces:**
```python
@dataclass(frozen=True)
class Component: id: str; title: str; kind: Literal["model","python-extra","online"]; size_mb: int | None; required: bool; note: str
def catalog() -> list[Component]
def status(c: Component) -> Literal["installed","missing"]
def install(c: Component, progress: Callable[[str], None], confirmed: bool) -> None   # raises if confirmed is False
def remove(c: Component) -> None
```
`python-extra` runs `uv sync --project <repo root> --extra whisper-legacy` in a subprocess inside `allow_network("install whisper-legacy")`, streams its output as progress, records the extra in `settings.optional_extras`, then does `importlib.invalidate_caches()` so the engine can be imported **without a restart** (S5: 52 s cold / 5 s warm, no lock error while the app runs, +670 MB). `remove` runs `uv sync` without the extra and tells the user to restart (S5: it succeeded even with torch loaded, but that is not guaranteed on other Windows builds). **Because a plain `uv sync` removes the extra, every code path that runs `uv sync` (T13, `autt setup`) must append `--extra whisper-legacy` when `settings.optional_extras` lists it; plain `uv run autt` keeps it.** If `uv` is not on PATH or the repo root has no `pyproject.toml`, show the exact manual command instead (untested: `uv pip install` variant). **Tests:** `install(..., confirmed=False)` does nothing; command line built correctly (fake runner), including the `--extra` carry-over; status flips after install; failure leaves `settings` unchanged.

### T13 `initialize.ps1`
**Files:** `initialize.ps1`; test `tests/test_initialize_ps1.py` (skipped off Windows): file is ASCII-only; `-DryRun` exits 0 and prints all seven steps and changes nothing; `-SkipModels` omits the download step; `-WithWhisperLegacy` adds the extra to the `uv sync` line. The script also reads `optional_extras` from `%LOCALAPPDATA%\AUTT\settings.json` (if present) and keeps those extras on every run, so re-running it never strips something the user installed (S5).
**Verify:** run the script for real on this PC after approval (uv and WebView2 are already present, so it exercises the "already satisfied" paths).

### T14 Latency harness
**Files:** `scripts/bench_latency.py` (takes `--wav`; replays it paced in real time through `TranscriptionSession` and prints partial-text lag p50/p95/max, time-to-first-partial and stop-to-final). **Targets, on this laptop (Parakeet), from the S4 simulation:** partial lag p95 ≤ 1.0 s (measured 0.45 s in the quiet run, 1.06 s in the busier run); stop-to-final ≤ 0.8 s for an open segment ≤ 10 s (measured 0.10–0.18 s on 2–10 s). Report percentiles and the machine state, never a single number; not promised for other hardware.

### T15 Offline proof
**Files:** `scripts/offline_proof.ps1`. Starts a transcription session of a test WAV, samples `Get-NetTCPConnection` for the AUTT process **and its child processes (WebView2 included)** every 200 ms, and reports every non-loopback remote endpoint (pywebview's own page server on `127.0.0.1:<random port>` is loopback and expected — S2). Also runs `autt` once with `HF_HUB_OFFLINE=1` and Wi-Fi-off instructions as a manual check. **Success = AUTT's own process makes zero outbound connections.** If WebView2 child processes connect somewhere, report it in the README as outside AUTT's control (its telemetry follows Windows diagnostic settings) — do not claim "zero network" for the whole window.

### T16 README, change log, concept doc — **README and change log DONE (2026-11-29)**; `Concept & Problem Solving.md` not updated yet
**Files:** `README.md`, `AUTT_Change_Log.md`, `Concept & Problem Solving.md`. README covers: Windows requirements, one-command setup (`initialize.ps1`), GUI/CLI usage, engines & languages, optional components and their sizes, offline-by-default and how it is enforced/proved, models location, `autt doctor`, themes, licences/attributions, skills folders and PR template. Written with `autt-docs-writing`. (Done early, 2026-11-29: the window, `doctor --engine/--wav` and the whole Build section.)

### T17 Standalone app build — **DONE (2026-11-29)** (owner request: exe files in a `Builds` folder, optional icon)
**Files:** `scripts/build.py` (entry), `scripts/autt.spec` (PyInstaller recipe), `scripts/autt_entry.py`, `src/autt/app_build.py` (shared by the script and the window), the `build` dependency group (`pyinstaller>=6.16`, `pillow`), `Builds/` in `.gitignore`; `gui/api.py` (`build_info`, `pick_icon`, `start_build`, `cancel_build`) and the Build dialog in `gui/web/`. Tests: `tests/test_app_build.py`, plus additions to `test_gui_api.py`, `test_main.py`, `test_doctor.py`, `test_models.py`, `test_offline.py`, `test_engines_registry.py`.
**Design.** PyInstaller onedir. Two programs share one `_internal` folder: `AUTT.exe` (window, no console) and `autt-cli.exe` (terminal; starts the CLI by default). Optional `--model ID` copies a downloaded model to `Builds\AUTT\models` (skipping `.cache` and `*.part`). The frozen app uses a bundled model only when it is complete and never deletes it. `--with-openai-whisper` adds torch. `--icon` takes .ico/.png/.jpg/.jpeg (PyInstaller converts pictures with Pillow). `build-info.json` records what is inside; the size estimate learns the app size from it. A built app keeps Audio, models and settings under `%LOCALAPPDATA%\AUTT`. Linux stops with a message (Windows only for now). The window runs `uv run --no-sync python scripts\build.py --prepare --yes`. Preparation uses `uv sync --locked --group build --no-install-project --inexact`, adding `--extra whisper-legacy` only when selected. This skips reinstalling AUTT and preserves existing extras.
**Reverified (this PC, 2026-11-29):** the real GUI `Api.start_build` subprocess and event stream produced a default build in 47 s, 301,950,946 bytes (about 302 MB). With Parakeet bundled plus a PNG icon: 58 s, about 972 MB (initial estimate 975 MB). The frozen `autt-cli.exe doctor --engine parakeet --wav tests\data\short_2s.wav`, with both `AUTT_DATA_DIR` and `AUTT_MODELS_DIR` pointing at absent user-cache folders, printed `[OK] Engine parakeet: loaded in 2.6 s; transcribed 2.5 s of audio in 0.35 s` and `  Text: Please send me the report today.` Both exes carried the PNG icon (centre pixel #39FF14). The final default build's doctor also exited 0 and transcribed the same WAV using the existing user model. This is not a native-window or microphone test; those remain deferred.
**Dialog verification and repairs:** production HTML/JS with a simulated bridge was exercised in a browser: model totals changed 302 -> 973 -> 1,459 -> 2,231 MB; the last selection automatically enabled and locked torch. At 2,676 MB free, a 2,677 MB requirement disabled Build. Python now rechecks space before uv starts and again before packing. An early completion event previously lost its log and left the UI running; state is now initialized before awaiting the bridge. The real subprocess check also caught `--no-install-project` being incorrectly passed to `uv run` (it belongs to `uv sync`); the two-stage preparation above fixes it. A regression test executes the actual GUI command with `--help`, not just a mocked argument comparison.
**Final checks:** `uv run --no-sync pytest -q -p no:cacheprovider` -> 295 passed, 2 skipped; four session-local DOM behavior checks passed; `node --check src\autt\gui\web\app.js` and `git diff --check` exited 0. No real torch-inclusive build was performed.
**Bug found and fixed.** `onnx_asr/__init__.py` calls `importlib.metadata.version("onnx-asr")` on import. PyInstaller does not bundle package metadata, so Parakeet failed in the build: "No package metadata was found for onnx-asr". Fixed with `copy_metadata("onnx-asr")` in the spec. The other bundled libraries either do not read their metadata on import or catch the error (`huggingface_hub`). The doctor's false `[OK]` is fixed in T10.

### Phase D — `Docs/` (after the app works) — **DONE (2026-11-29)**
Page set from the `autt-docs-writing` skill: `00_Start_Here`, `01_How_It_Works`, `02_pywebview_Explained`, `03_Engines_and_Languages`, `04_Latency_Budget`, `05_Themes`, `06_Models_and_Setup`, `07_Privacy_and_Offline`, `08_Troubleshooting`. First-principles + Feynman, mermaid + ASCII, measured numbers only.
**Verified:** every "Try it" command was run; all 12 mermaid diagrams parse and render in headless Microsoft Edge (Mermaid 12.4.0); every code fence closes; relative links and `Prerequisites`/`Next` lines checked by script.

## Execution strategy — single frontier model (decided 2026-11-28)

The owner chose **one frontier model for the whole build**: it keeps the full context, so there are no handoff errors between tasks. The rest of this section records the alternative that was considered, in case cost ever matters.

**Considered, not chosen — "hybrid by risk".** A frontier model drafts and a cheaper model writes the code. It works **if "drafts" means the plan, the failing tests and the interface stubs, not prose.** A cheaper model fills any gap in a step with a confident guess; a failing test leaves no gap. The vendored `writing-plans` skill says the same: a native run "runs well with a mid-tier session model, since the plan carries the design".

| Who | Does what |
|---|---|
| **Frontier model** (the one that wrote this plan) | The plan (done) · for every task, the failing tests + interface stubs (step 1–2) · the risky core **T7–T9** (threads, latency, shared interfaces) · the T11 visual design direction · the final whole-branch review |
| **Mid-tier model** (Sonnet / GPT-class) | Turn the given tests green for T1–T6, T10, T12–T16 and `initialize.ps1`; HTML/CSS after the design is approved; each task ends with command output pasted (verification-before-completion) |

Rules for the handoff: the plan lives in the repo (this file); each task gets a brief that contains only its own section plus Global Constraints; the implementer may not change a test or an interface to make it pass — it must report back; nobody commits. **If one model can hold the context and the budget allows, one frontier model for everything is simpler and has fewer handoff errors**; use the split to save cost, not to improve quality. If T7–T9 tests keep failing for the cheaper model, take them back.

## Later version — Termux / Linux / macOS (not planned in detail)

`initialize.sh`, a `parec`/`termux-microphone-record` `AudioSource`, platform markers in `pyproject.toml`, CLI-first (pywebview cannot run in Termux; a local web UI on `127.0.0.1` is the likely way), and a `sherpa-onnx` spike (it ships Android wheels). All unverified until tried on real devices.

## Self-review

- **Spec coverage:** engine dropdown + language (T3/T5/T6/T11, S3) · preload (T11, session status) · partials (T7/T9) · no temp file/ffmpeg (T5/T6, deps) · Copy/Save after Stop (T11) · `--cli` (T10) · 3 themes (T11) · Languages tab (T11 + `languages.py`) · Info tab with optional items and sizes (T11/T12) · in-app install of openai-whisper + torch with a size warning (T12, S5) · offline by default + opt-in API (T2, T6, T11, T15) · `initialize.ps1` (T13) · README (T16) · `Docs/` last (Phase D) · models outside git (T4) · skills + PR template + drift test (T0) · Windows only · Phase 2 items excluded.
- **Type consistency:** `Engine.transcribe(audio, language)`, `Event.kind`, `Settings`, `Component`, `allow_network(reason)` are used identically wherever they appear.
- **Known risks:** all six spikes passed (see Spike results), so no task needed its fallback. Remaining risks: WebView2 child-process traffic (T15, report honestly), the Windows microphone-permission registry key (T10, unverified), `uv` not on PATH when the app is launched another way (T12 shows the manual command), the 0.3–0.6 s lock lag (T9/T14), and numbers that come from one laptop (T14 reports percentiles).
