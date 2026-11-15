# AUTT: `AU`dio `T`o `T`ext

A terminal-only interactive transcription CLI with Rich UI, microphone status, and offline-first speech recognition.

## Prerequisites

- **Python 3.12+**
- **ffmpeg** — required for the `offline` engine (`openai-whisper` shells out to `ffmpeg` internally to decode audio) and used to save recordings as MP3 instead of WAV.

  **You don't need to install this manually.** `uv sync` pulls in the `imageio-ffmpeg` package, which bundles a static ffmpeg binary; AUTT automatically provisions it onto `PATH` at runtime if no system-wide `ffmpeg` is found. If you already have `ffmpeg` installed system-wide, that one is used instead.

  If auto-provisioning ever fails for your platform, install ffmpeg manually as a fallback:
  - Windows: `winget install ffmpeg` (or `choco install ffmpeg`)
  - macOS: `brew install ffmpeg`
  - Linux: `apt install ffmpeg` (or your distro's package manager)

## Install

1. Ensure Python 3.12+ is available.
2. From the repository root, sync dependencies with [uv](https://docs.astral.sh/uv/) (this creates `.venv` and installs everything pinned in `uv.lock`):

```bash
uv sync
```

3. If you prefer, you can also install dependencies manually with pip:

```bash
python -m pip install -U "rich" "soundcard" "openai-whisper" "pynput" "openai>=1.0.0" "imageio-ffmpeg" "silero-vad"
```

4. Run via `uv` from the repository root:

```bash
uv run -m autt
```

## Usage

Start the app and follow the interactive flow:

```bash
uv run -m autt --stop-key esc --max-seconds 360 --engine offline
```

Do not put an extra `--` between `autt` and its options: `uv run -m autt` already
forwards the remaining arguments to AUTT.

On launch, AUTT shows a random ASCII-art banner (see `src/autt/banners.py`), then the
Rich instructions panel, and waits for Enter before starting recording.

### Enter-to-start
The CLI does not record until you press Enter. This gives you time to prepare before the countdown begins.

### Stop key
The default stop key is `esc`.
You can configure it with `--stop-key`.
Example:

```bash
uv run -m autt --stop-key q
```

Press the configured key while listening to stop immediately.

### Max listening time
By design, recordings are capped at `360` seconds (6 minutes) by default.
If you need longer sessions, override it with `--max-seconds`:

```bash
uv run -m autt --max-seconds 1200
```

If recording reaches the threshold, it stops automatically and begins transcription.

### Audio source: pick your microphone or system speaker
If you don't pass `--source`, AUTT detects your audio devices and prompts you to choose one interactively, e.g.:

```text
Select an audio source:
  1. 🔊 System speaker (Headphones (Realtek(R) Audio)) (default)
  2. 🔊 System speaker (Speakers (Realtek(R) Audio))
  3. 🎧 External Microphone (Realtek(R) Audio) (default)
  4. 🎙️ Microphone Array (Intel® Smart Sound Technology for Digital Microphones)
```

System speaker entries capture whatever is playing on that output device (loopback), which is useful for transcribing a meeting, video, or call instead of your voice.

This menu is detected **dynamically** each time you run AUTT — it queries the OS for devices it currently considers connected/active (on Windows, this is the same "active endpoints" list shown in Windows Sound Settings). Practically:

- A "Headphones" or headset entry only shows up while it's actually plugged in; unplug it and it disappears the next time you run the app.
- Devices that aren't connected are simply not listed — there are no hardcoded/fake entries.
- If no audio device at all is detected, AUTT shows a clear error instead of a broken menu.

(Note: some onboard audio jacks lack jack-detection support in their driver, in which case the OS itself may keep showing that port as "active" even with nothing plugged in — that's a driver limitation, not something AUTT controls, and you'd see the same behavior in Windows' own sound settings.)

To skip the prompt (e.g. for scripting), pass `--source` explicitly to use the default device for that kind:

```bash
uv run -m autt --source microphone
uv run -m autt --source system
```

System audio capture works out of the box on **Windows** (WASAPI loopback via the `soundcard` package). On Linux/macOS it depends on a monitor/virtual audio device being available and may not work.

### Silence detection (VAD) and live mode
By default, AUTT runs **voice activity detection (VAD)** using [Silero VAD](https://github.com/snakers4/silero-vad): after recording, silent stretches are automatically trimmed out before transcription, so Whisper only processes actual speech (faster, and cleaner transcripts). Disable it with `--no-vad` to transcribe the full recording including pauses:

```bash
uv run -m autt --no-vad
```

**Live mode** transcribes each utterance as you pause, instead of once at the end. Pass `--stream`:

```bash
uv run -m autt --stream
```

In live mode, AUTT uses the same VAD to detect where each spoken phrase begins and ends, and shows the transcript growing in real time in a live panel. Combine it with `--source system` to live-caption a meeting or video.

The silence-detection/streaming logic lives in `src/autt/vad.py` (batch trimming) and `src/autt/streaming.py` (live segmentation) — see [Concept & Problem Solving.md](Concept%20&%20Problem%20Solving.md) for a from-first-principles explanation of how it works.

### Engine selection
The default engine is `offline`.

- `--engine offline`: Uses local `openai-whisper` models.
- `--engine api`: Uses OpenAI API transcription.

For `--engine api`, set `OPENAI_API_KEY` in your environment.
If missing, the app shows a Rich error and exits.

### Offline model notes
Offline transcription uses `whisper` and downloads a model on first use if needed.
Expected model sizes:

- `tiny` / `base`: ~70-100MB
- `small`: ~250MB
- `medium` / `large`: 1GB+

Use `--model small` or `--model tiny` for faster startup and smaller downloads.

### Save transcript and audio flow
As soon as recording stops, the captured audio is temporarily written to the `Audio/` folder (e.g. `Audio/AUTT_Audio_20260719-154207.wav.tmp`) as a safety-net copy while transcription runs. **This temporary file is deleted automatically at the end of the run unless you explicitly choose to keep it** — nothing lingers in `Audio/` by default.

After recording and transcription complete, the app asks:

```text
Save transcript? (y/n)
```

If yes, it saves to a file like:

```text
transcript-20260719-154207.txt
```

Then the app asks whether to save the audio recording:

```text
Save audio recording? (y/n)
```

- If **yes**, the audio is written to the `Audio/` folder with a name like:

  ```text
  Audio/AUTT_Audio_20260719-154207.mp3
  ```

  If `ffmpeg` is unavailable, the tool falls back to saving a WAV file instead (`AUTT_Audio_20260719-154207.wav`) and reports that fallback.

- If **no**, the audio is discarded and the temporary file is removed — nothing is kept on disk.

The `Audio/` folder is added to `.gitignore` so recorded files (temporary or saved) are never committed.

## Project structure

```text
AUTT/
├── LICENSE
├── README.md
├── main.py                  # Convenience entrypoint (adds src/ to sys.path)
├── pyproject.toml           # Project metadata, dependencies, tool config
├── uv.lock                  # Locked dependency versions (committed for reproducible installs)
├── src/
│   └── autt/
│       ├── __init__.py      # Package exports (main)
│       ├── __main__.py      # `python -m autt` entrypoint
│       ├── audio.py         # Device enumeration + microphone/system-audio recording (soundcard)
│       ├── banners.py       # Random ASCII-art "AUTT" startup banners
│       ├── ffmpeg_support.py# Auto-provisions ffmpeg from imageio-ffmpeg if not on PATH
│       ├── keyboard.py      # pynput stop-key listener
│       ├── main.py          # CLI entrypoint and interactive flow
│       ├── streaming.py     # Live (--stream) transcription, VAD-segmented per utterance
│       ├── transcriber.py   # Offline/API transcription abstraction (whisper/openai)
│       ├── ui.py            # Rich panels and layout
│       └── vad.py           # Silero VAD silence detection / trimming
└── tests/
    └── test_autt.py         # Unit tests
```

## Tests

Run the unit tests with `uv`:

```bash
uv sync --extra test
uv run pytest
```

Or, if dependencies are already installed in your active environment:

```bash
python -m pytest tests
```

These tests verify filename formatting and stop/max-time state behavior.

## Concept

- Curious how "converting audio to text" actually works under the hood, and what you'd
need to know to build something like this yourself? 
- See [Concept & Problem Solving.md](Concept%20&%20Problem%20Solving.md) for a 
`from-first-principles walkthrough`: how the problem was broken down, which Python modules solve each piece (and why), the code architecture with ASCII flow diagrams, and a suggested learning path if you want to build a similar tool on your own.

