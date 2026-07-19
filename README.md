# AUTT: `AU`dio `T`o `T`ext

A terminal-only interactive transcription CLI with Rich UI, microphone status, and offline-first speech recognition.

## Install

1. Ensure Python 3.12+ is available.
2. From the repository root, initialize the uv project and sync dependencies:

```bash
uv init
uv sync
```

3. If you prefer, you can also install dependencies manually with pip:

```bash
python -m pip install -U "rich" "sounddevice" "openai-whisper" "pynput" "openai"
```

4. Run via `uv` from the repository root:

```bash
uv run -m autt
```

## Usage

Start the app and follow the interactive flow:

```bash
uv run -m autt -- --stop-key esc --max-seconds 360 --engine offline
```

On launch, the app shows Rich instructions and waits for Enter before starting recording.

### Enter-to-start
The CLI does not record until you press Enter. This gives you time to prepare before the countdown begins.

### Stop key
The default stop key is `esc`.
You can configure it with `--stop-key`.
Example:

```bash
uv run -m autt -- --stop-key q
```

Press the configured key while listening to stop immediately.

### Max listening time
Default maximum listening time is `360` seconds.
Configure with `--max-seconds`:

```bash
uv run -m autt -- --max-seconds 120
```

If recording reaches the threshold, it stops automatically and begins transcription.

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

If yes, the audio is written to the `Audio/` folder with a name like:

```text
Audio/Autt-20260719-154207.mp3
```

If `ffmpeg` is unavailable, the tool falls back to saving a WAV file instead and reports that fallback.

The `Audio/` folder is added to `.gitignore` so recorded files are not committed.

## Project structure

- `src/autt/main.py`: CLI entrypoint and interactive flow
- `src/autt/ui.py`: Rich panels and layout
- `src/autt/keyboard.py`: pynput stop key listener
- `src/autt/audio.py`: microphone recording
- `src/autt/transcriber.py`: offline/api transcription abstraction

## Tests

Run the unit tests with:

```bash
python -m pytest tests
```

These tests verify filename formatting and stop/max-time state behavior.
