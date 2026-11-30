---
name: autt-project-learnings
description: Use when changing or verifying AUTT's audio pipeline, Windows GUI, offline behavior, model setup, builds, or project documentation; captures decisions and pitfalls from building the app.
---

# AUTT project learnings

## Start with the user's intent

- AUTT is a personal, Windows-first transcription app. The desktop window is the
  default; `uv run autt --cli` is the terminal alternative. Linux and Termux were
  deferred, not promised as working.
- Keep transcription offline by default. Downloads and the optional online engine
  require a clear user-initiated action; explain what leaves the machine. Optional
  models and torch should not silently become default dependencies.
- Preserve microphone and speaker capture, live drafts, finalized text, and the
  ability to copy or save the transcript and optionally save audio. Keep Dark as
  the default theme alongside Light and Joker unless the user changes that decision.
- The owner handles commits. Do not commit or push unless explicitly requested.
  Ask before opening a visible test window or using a real microphone or speakers.
- When a request is for a separate project or folder, write there, not in AUTT.
  Explain scope changes or assumptions before implementing them.

## Measure the real experience

1. Establish a baseline with a reproducible clip, engine, machine and settings.
   Measure first draft, final text after a pause, and Stop-to-final separately;
   include model loading when evaluating cold-start experience.
2. Test the actual capture, VAD, segmenter and worker path where practical. A
   replay is useful but is not a real-microphone or native-window test. Report
   which was exercised and what remains untested.
3. Keep capture independent of inference. In `src/autt/session.py`, final jobs
   take priority and pending drafts are latest-wins; a draft already running can
   still delay a final. Measure this before claiming a latency improvement.
4. Preserve event ordering and stop behavior: an ended sentence gets a final
   event, and `stopped` comes last. Exercise slow engines, stopping mid-sentence,
   device failures and in-flight work, not only the happy path.
5. Feed engines VAD-confirmed speech: noise can produce invented words. Retest
   real audio when changing thresholds instead of assuming silence equals speech.

## Privacy, paths and models

- Verify that `offline.enforce()` is actually invoked by every relevant entry
  point. A displayed "offline" label alone is not enforcement.
- The guard controls Python networking, not necessarily WebView2 or child
  processes. Do not claim whole-app zero network activity without testing it.
- Resolve real folders through `src/autt/paths.py`; show portable labels such as
  `AUTT/models` but use resolved paths for opening and saving. Test overrides and
  packaged mode; never embed a developer's absolute path.
- Models are downloaded separately from `uv sync`, stored outside Git, and need
  explicit user approval. Preserve partial-download, validation and disk-space
  checks when modifying `src/autt/models.py`.
- A plain `uv sync` can remove the optional `whisper-legacy` extra. When changing
  setup or builds, test how the requested extras are retained or installed and
  make any storage and network costs visible.

## Windows GUI and build pitfalls

- A worker can emit build output or finish before the JavaScript bridge call
  returns. Initialize state and clear the log *before* `start_build`, and test
  an early completion; otherwise a late reset can lose output or show a stuck UI.
  See `src/autt/gui/web/app.js` and `src/autt/gui/api.py`.
- Recheck free space at action time and during the build rather than relying on
  the value shown when a dialog opened. Test both the UI and backend checks.
- On Windows, the running GUI can lock the editable executable. The build uses
  `uv run --no-sync` and prepares dependencies with `uv sync --locked --group
  build --no-install-project --inexact`; `--no-install-project` belongs to
  `uv sync`, not `uv run`. Exercise the actual command, not just a mocked list.
- PyInstaller may omit distribution metadata needed at runtime: the spec copies
  `onnx-asr` metadata. Verify a frozen executable with `doctor --engine`, not
  just a successful pack. A packaged build is a snapshot: rebuild it after
  source or version changes before describing it as current.
- `doctor` must import packages and report import failures, not just detect a
  package name. Verify any offline or device claims separately from the label.
- Windows device resets may occur during capture; preserve captured audio and
  show the cause. Test reconnect and failure paths in
  `src/autt/sources/soundcard_source.py`. Verify real devices only with consent.

## Explain and verify

- For `Docs/` and README explanations, follow `autt-docs-writing`: first
  principles, clear diagrams and measured rather than guessed numbers.
  Explain `autt doctor` and distinguish implemented features from plans.
- Keep `AUTT_Change_Log.md` a normal personal-project changelog with its linked
  index and release sections. Use author **Hari**; do not add ticket, root-cause,
  proof or closure sections unless asked.
- Check the existing tests and run the smallest relevant set after edits have
  completed. Do not start a test concurrently with the changes it validates.
  Report actual results and skipped or untested cases; do not infer GUI or
  hardware success from unit tests.
- When updating skills, mirror the live and study trees exactly:
  `.github/skills/` and `Agent/Skills/`. Run
  `uv run --no-sync pytest -q -p no:cacheprovider tests/test_skills_sync.py`.
