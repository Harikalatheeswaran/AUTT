# AUTT — Change Log

## Index

- [v2.1 - Silence detection and live streaming](#change-v2-1)
- [v3.0.0 - Desktop window and live transcription](#change-v3-0-0)
- [Unreleased](#change-unreleased)

Entries are listed oldest first.

---
---
---

<a id="change-v2-1"></a>
# v2.1 - Silence detection and live streaming

**Date:** 2026-09-01

**Author:** Hari

### Added

- Silero voice activity detection (VAD) to trim silence before transcription. Use
  `--no-vad` to disable it.
- `--stream` to show a transcript after each utterance instead of waiting until recording
  ends. It also supports system audio with `--source system`.
- Shared device selection for batch and streaming capture.
- Documentation explaining silence detection and live mode.

### Notes

- The Silero VAD model is downloaded by the `silero-vad` package.
- Live transcription was performed after each pause, on the main thread.

---
---
---

<a id="change-v3-0-0"></a>
# v3.0.0 - Desktop window and live transcription

**Latest release**

**Date:** 2026-11-29

**Author:** Hari

### Added

- A pywebview desktop window with live draft and final text, an audio level meter,
  Copy all, Save transcript and Save audio buttons.
- Microphone and speaker audio capture, with an optional prompt to save the recording.
- Light, Dark and Joker themes, with Dark as the default.
- Engine and language selection: Parakeet V3 by default, faster-whisper for broader
  language support, optional openai-whisper, and an explicitly opted-in OpenAI API engine.
- Background model loading and separate capture and transcription threads.
- Model downloads through the window or `autt setup`, with models stored outside Git.
- `autt doctor` for checking the local installation, devices, models and optional engines.
- A standalone Windows build script and in-app build dialog, with optional models and icon.
- A [learning guide](Docs/00_Start_Here.md), updated README and agent skills.

### Changed

- `uv run autt` opens the desktop window; use `uv run autt --cli` for the terminal.
- Audio is passed to the engine in memory. Transcription is offline by default; downloads
  and the optional OpenAI API engine require network access.
- Application folders are resolved at runtime and can be overridden with environment
  variables.
- Torch is optional and installed with the `whisper-legacy` extra.
- Previously saved `super-dark` theme settings are migrated to `dark`.

### Breaking changes

- `--stream` and `--no-vad` were removed; live transcription is enabled by default.
- Models are no longer fetched automatically on first use. Download a model in the window
  or run `uv run autt setup`.
- A plain `uv sync` removes the optional `whisper-legacy` extra; include
  `--extra whisper-legacy` when it is needed.

### Limitations and future work

- The final code has not been tested with a real microphone in the native window.
- The standalone app in `Builds\AUTT` must be rebuilt for v3.0.0.
- In-app installation of openai-whisper, one-step setup and further latency and
  network monitoring are planned, not yet available.
- The offline guard covers Python sockets; WebView2's own network use has not been measured.
- Windows is supported for now; Linux and Termux are deferred.
- Ideas for later include a global hotkey, auto-paste, an overlay, a system tray,
  history, custom vocabulary and filler-word removal.

---
---
---

<a id="change-unreleased"></a>
# Unreleased

**Author:** Hari

### Added

- A **Clear** button above the transcript empties the text before a new recording, with an
  **Undo** for a few seconds. The recorded audio is kept, so it can still be saved.
- `uv run autt --rebuild` deletes the previous standalone app in `Builds\AUTT`, if there is one, and
  builds a new one. It takes the same options as `scripts\build.py`.
- In the Input list, the Microphones and Speakers headings have their own colours in every theme.
