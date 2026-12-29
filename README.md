# AUTT : `AU`dio `T`o `T`ext

**Version 3.0.0.** AUTT is a Windows-first, offline-by-default transcription app. It captures microphone or
speaker audio, shows the text live while you talk, and runs speech recognition on this
computer. `uv run autt` opens a window; `uv run autt --cli` runs the same thing in the
terminal. You can also [build AUTT as a standalone app](#build-a-standalone-app-exe)
(`AUTT.exe`) that runs without Python or uv.

New to how it works? Read the [learning guide](#learn-how-it-works) in [`Docs/`](Docs/00_Start_Here.md).
If something does not work, run [`uv run autt doctor`](#what-is-autt-doctor) first.

## Requirements

- Windows 10 or later
- Python 3.12+ and [uv](https://docs.astral.sh/uv/) (only to run from source or to build the app)
- WebView2 Evergreen Runtime for the window (Windows 11 has it; not needed for `--cli`)

## Install and choose a model

From the repository root:

```powershell
uv sync
uv run autt
```

`uv sync` installs Python dependencies; it does **not** download speech models.
The window opens even without a model: choose an engine, then click **Download** to
fetch its model. Models stay in `%LOCALAPPDATA%\AUTT\models`, outside Git. Torch and
the build tools are optional and are not installed by plain `uv sync`.

If you prefer preparing a model from the terminal, `autt setup` downloads Parakeet V3
by default. This intentionally uses the network. To see all choices and download status:

```powershell
uv run autt setup
uv run autt setup --list
uv run autt setup --model faster-whisper-small
uv run autt setup --model openai-whisper-small
uv run autt doctor
```

The openai-whisper fallback is optional and requires the larger PyTorch dependency:

```powershell
uv sync --extra whisper-legacy
uv run autt setup --model openai-whisper-small
```

## Run

### The window (default)

```powershell
uv run autt
```

1. Pick the **Input** (a microphone, or a speaker to capture what the PC plays), the
   **Engine** and, optionally, the **Language**.
   If the chosen model is not downloaded yet, the window offers a
   **Download** button. Offline transcription needs no internet after that download;
   the optional OpenAI API engine sends audio online only after confirmation.
2. Press the round green **▶️** button. It turns into a red **🟥** and the timer runs.
3. Talk. Text appears within about a second: grey while AUTT is still listening to that
   sentence, normal once you pause and it is final.
4. Press **🟥** to stop. AUTT asks whether to save the recording (WAV, in the `Audio`
   folder). Then **Copy all**, **Save transcript** and **Save audio (WAV)** are ready.
5. Optional: press **Clear** to empty the text. **Undo** brings it back for a few seconds, and
   the recording is kept. Starting a new recording also clears the old text.

Other parts of the window:

- **Theme** menu: Light, **Dark** (the default) or Joker (neon green and purple on black).
  Saved `super-dark` settings automatically become `dark`; other saved theme choices are kept.
- **Languages** tab: which engine to use for which language.
- **Info** tab: what AUTT keeps on this PC, and buttons to open the models and Audio folders.
- **Docs** tab: an offline learning guide with quick start, the audio-to-text pipeline,
  pywebview and threads, models, storage, privacy and troubleshooting.
- **About** tab: the version, and the libraries AUTT is built with.
- **⋯** (More options): **Build app…**. It appears only when AUTT runs from its source
  folder. See [Build a standalone app](#build-a-standalone-app-exe).

Folder labels are shortened, for example `AUTT/Audio`, `AUTT/models` and
`AUTT/settings.json`. Each shows whether it belongs to the project, the packaged app,
user app data or a custom location. These are display labels, **not** paths passed to
Windows: the Open buttons resolve the current folders through Python. No file is
moved by this display change. Custom locations show their final file or folder name
under the AUTT label; build logs and native file dialogs can still show full paths.

### The terminal (`--cli`)

The Rich terminal interface is available with `--cli`:

```powershell
uv run autt --cli
uv run autt --cli --engine faster-whisper --language ta --source microphone
uv run autt --cli --engine offline --device 2
uv run autt --cli --list-devices
```

The CLI lists detected audio devices when it needs you to choose one. `--source
microphone` or `--source system` selects that device type's default; `--device` selects
an entry by its displayed number or device ID. Press Enter to begin, then press Esc by
default to stop. Use `--stop-key q` to choose another stop key and `--max-seconds 600`
to change the 6-minute safety limit.

Available engines:

| Engine | Runs locally? | Language notes |
|---|---|---|
| `parakeet` (default) | Yes | Fast; European languages, including English |
| `faster-whisper` | Yes | Broad language coverage, including Tamil and Hindi |
| `openai-whisper` | Yes | Optional legacy fallback; install `whisper-legacy` first |
| `openai-api` | No | Sends audio to OpenAI only after you explicitly type `SEND` |

`offline` is an alias for `parakeet`; `api` is an alias for `openai-api`.
Use `--model MODEL_ID` to select a downloaded model and `--language en` (or another
language code) to provide a language hint when the selected engine supports it.

The CLI prints the transcript when you stop. It does not save audio or transcripts
automatically; the window has the one-click copy and save buttons.

## What is `autt doctor`?

`autt doctor` is AUTT's **self-check**. Think of the dashboard lights when you start a car:
in about three seconds it looks at everything AUTT needs on this PC and prints one line per
part, so you can see which part is missing before you try to record.

- It is **local and offline**: it prints `Mode: OFFLINE`, contacts no server, and never
  opens a microphone or records sound.
- It changes nothing: it only reads.
- Run it after installing, after a Windows or driver update, after copying a built app to
  another PC, or whenever the window or the CLI does not behave.

```powershell
uv run autt doctor
uv run autt doctor --engine                      # also load Parakeet and transcribe 1 s of silence
uv run autt doctor --engine faster-whisper --wav tests\data\short_2s.wav
Builds\AUTT\autt-cli.exe doctor --engine         # the same check inside a built app
```

Output on the development laptop (2026-11-29, exit code 0, 2.8 s):

```text
AUTT Doctor
Mode: OFFLINE
[OK] Python 3.14.2 (requires 3.12+)
[OK] Package: faster-whisper
[OK] Package: huggingface_hub
[OK] Package: numpy
[OK] Package: onnx-asr
[OK] Package: onnxruntime
[OK] Package: openai
[OK] Package: platformdirs
[OK] Package: pynput
[OK] Package: pywebview
[OK] Package: rich
[OK] Package: soundcard
[OK] WebView2 Runtime 158.0.4370.45
[OK] Windows microphone permission: allowed. Check Settings > Privacy & security > Microphone (ms-settings:privacy-microphone).
[OK] Audio devices detected: 2
  🔊 System speaker (Speakers (Realtek(R) Audio)) (default)
  🎙 Microphone Array (Intel® Smart Sound Technology for Digital Microphones) (default)
[OK] Model: parakeet-v3-int8
[OK] Model: faster-whisper-small
[MISSING] Model: faster-whisper-base
[MISSING] Model: openai-whisper-small
[OK] Model: openai-whisper-base
```

What each line checks:

| Line | What it looks at | If it is not `[OK]` |
|---|---|---|
| `Python ...` | the Python running AUTT (3.12 or newer) | install a newer Python, then `uv sync` |
| `Package: ...` | each required library really imports | `uv sync`; `[FAILED]` also prints the reason |
| `WebView2 Runtime` | the Windows component that draws the window | `winget install --id Microsoft.EdgeWebView2Runtime -e`, or use `--cli` |
| `Windows microphone permission` | Settings > Privacy & security > Microphone | allow microphone access; `UNKNOWN` is only a warning |
| `Audio devices detected` | microphones and speakers AUTT can record from | connect a device |
| `Model: ...` | whether each model is completely on disk | download the one you want (window or `uv run autt setup`) |
| `Engine ...` (with `--engine`) | the engine loads and transcribes, with timings | see the printed reason; `--wav` also prints the text |

The status words: `[OK]` works, `[MISSING]` not installed or not downloaded, `[FAILED]`
installed but broken (with the reason), `[BLOCKED]` Windows denies the microphone,
`[UNKNOWN]` Windows did not say, `[INFO]` a note.

**Exit code:** `0` when AUTT can run. `1` for an old Python, a missing or broken package,
missing WebView2, a denied microphone, no audio devices, no downloaded model at all, or a
failed `--engine` check. A `[MISSING]` model that you do not use is normal and does not fail
the check. The permission line reads a Windows setting; it does not prove that recording
works, so a detected but silent microphone still passes. The OpenAI API engine is never
tested, because that would send audio online.

More symptoms and fixes: [Docs/08_Troubleshooting.md](Docs/08_Troubleshooting.md).

## Build a standalone app (.exe)

You can turn AUTT into a normal Windows app: a folder with `AUTT.exe` (the window) and
`autt-cli.exe` (the terminal), which runs on any Windows 10/11 PC without Python or uv.
[PyInstaller](https://pyinstaller.org) does the packing. It copies Python, AUTT and every
library AUTT uses into one folder.

Run these from the AUTT source folder. The first build downloads PyInstaller and Pillow
once, into the `build` dependency group in `pyproject.toml`. Plain `uv sync` never
installs them.

### Rebuild with one command

```powershell
uv run autt --rebuild
```

This deletes the previous build in `Builds\AUTT`, if there is one, and builds a new one. Use it
after you change or update AUTT. It installs the build tools by itself the first time, and it
takes the same options as the script below:

```powershell
uv run autt --rebuild --icon .\logo.png --model parakeet-v3-int8
uv run autt --rebuild --help
```

- Options are not remembered: give `--icon` and `--model` again if the old build had them.
- The old build is deleted only when the new one is ready to be packed. If AUTT is still
  running from that folder, nothing is deleted and it asks you to close it.
- Your recordings, settings and downloaded models are kept; they live outside `Builds\`.

### Default build

```powershell
uv run --group build python scripts\build.py
```

On the development PC it takes about a minute and makes a roughly 302 MB folder;
other machines and library versions may differ. No speech model is inside: the app
offers to download one when needed, like `uv run autt` does.

### Build with your own icon

```powershell
uv run --group build python scripts\build.py --icon .\logo.png
```

`--icon` takes a `.ico`, `.png`, `.jpg` or `.jpeg` file. PyInstaller converts other pictures
to `.ico` with Pillow; a square picture of at least 256 × 256 pixels looks best. Both exe
files get the icon. Without `--icon` they show PyInstaller's standard icon.

### More options

| Option | What it does |
|---|---|
| `--model parakeet-v3-int8` | Puts this model inside the app, so it works offline from the first start. Repeat for more models. See `uv run autt setup --list` for the IDs. Adds the model's size (Parakeet V3: 671 MB). |
| `--with-openai-whisper` | Includes the openai-whisper engine and torch (about 627 MB more). Needed for `--model openai-whisper-*`. |
| `--out .\Exports` | Builds into `Exports\AUTT` instead of `Builds\AUTT`. Relative paths start at the terminal's current folder. |
| `--rebuild` | Deletes the previous build first. `uv run autt --rebuild` does this for you. |
| `--yes` / `-y` | Does not ask before downloading a model that is not on this PC yet. |

Everything together, a Parakeet app with your icon:

```powershell
uv run --group build python scripts\build.py --model parakeet-v3-int8 --icon .\logo.png
```

To include openai-whisper, add `--extra whisper-legacy` so uv installs torch first:

```powershell
uv run --group build --extra whisper-legacy python scripts\build.py --with-openai-whisper
```

### Build from the window

In `uv run autt`, open **⋯ → Build app…**. Tick the models to put inside, choose
whether to include openai-whisper (torch), and optionally pick a picture for the icon.
The estimated size updates as you tick models or torch. Selecting an openai-whisper
model automatically includes torch. The dialog disables **Build** when free space
is below the estimate plus 20% working space; Python checks again before launching
uv and before packing. This is an estimate, not a guarantee of peak disk use.
**Build** confirms the listed downloads and shows build messages live.
**Stop build** cancels it, and **Open folder** shows the result. It runs the same
`scripts\build.py` as above. It first uses
`uv sync --locked --group build --no-install-project --inexact` to prepare dependencies
(plus `--extra whisper-legacy` if selected), without reinstalling AUTT or removing
existing extras. The menu is not shown inside a built app: a built app cannot rebuild itself.

### What you get

```text
Builds\
├── AUTT\                  <- the app: zip this whole folder to share it
│   ├── AUTT.exe           <- opens the window
│   ├── autt-cli.exe       <- the terminal version; also: autt-cli.exe doctor, autt-cli.exe setup
│   ├── _internal\         <- Python and the libraries (do not move files out of here)
│   ├── models\            <- only if you used --model
│   └── build-info.json    <- what is inside: version, models, sizes, icon
└── .work\                 <- PyInstaller's scratch files; safe to delete
```

`Builds\` is in `.gitignore`. Share the app as a zip file or a GitHub Release, not in Git.
`AUTT.exe` and `autt-cli.exe` must stay next to `_internal\`.

Check a build on any PC:

```powershell
Builds\AUTT\autt-cli.exe doctor --engine
```

### Where a built app keeps its files

| What | Running from source (`uv run autt`) | Built app |
|---|---|---|
| Speech models | `%LOCALAPPDATA%\AUTT\models` | `AUTT\models` inside the app first, then `%LOCALAPPDATA%\AUTT\models` |
| Saved recordings | `Audio\` in the AUTT source folder | `%LOCALAPPDATA%\AUTT\Audio` |
| Settings | `%LOCALAPPDATA%\AUTT\settings.json` | the same |

Both use the same models folder, so a build on this PC finds the models you have
already downloaded. The environment variables `AUTT_DATA_DIR`, `AUTT_MODELS_DIR` and
`AUTT_AUDIO_DIR` move these folders.

### Good to know

- **Close the app before you rebuild.** Each build replaces `Builds\AUTT`. If `AUTT.exe` or
  `autt-cli.exe` from that folder is running, Windows refuses ("access is denied").
- **Windows only for now.** On Linux, the Python build script stops with a clear message.
  It does not generate a non-working `.sh` launcher.
- **The built app is still offline by default.** It contacts the internet only to download a
  model you asked for, or for the OpenAI API engine after you confirm.
- Windows SmartScreen may warn the first time someone runs an exe that is not code-signed
  and came from the internet (for example a downloaded zip). Choose **More info → Run anyway**.

## Tests

```powershell
uv sync --extra test
uv run pytest
```

Most tests use fake audio devices and engines. Tests marked `slow` load a real model
only when its files are already available.

## Learn how it works

The [`Docs/`](Docs/00_Start_Here.md) folder explains AUTT from first principles, with
diagrams, an everyday analogy per idea, numbers measured on a real PC, and commands to try
yourself. Read it in order, or jump to the question you have:

| Page | The question it answers |
|---|---|
| [00 · Start here](Docs/00_Start_Here.md) | How does AUTT work, and in which order should I read about it? Glossary included. |
| [01 · How it works](Docs/01_How_It_Works.md) | How do sound, samples, the voice detector and sentences become text? |
| [02 · pywebview explained](Docs/02_pywebview_Explained.md) | How does an HTML page talk to Python, and why not Streamlit or Pyodide? |
| [03 · Engines and languages](Docs/03_Engines_and_Languages.md) | Which engine for which language, and why does the language hint help? |
| [04 · Latency budget](Docs/04_Latency_Budget.md) | Where does the second between speaking and text go? |
| [05 · Themes](Docs/05_Themes.md) | How do the three themes work, and how is readability tested? |
| [06 · Models and setup](Docs/06_Models_and_Setup.md) | What does `uv sync` install, and where do the models go? |
| [07 · Privacy and offline](Docs/07_Privacy_and_Offline.md) | How does AUTT stop itself from going online? |
| [08 · Troubleshooting](Docs/08_Troubleshooting.md) | Something does not work: what now? |

The window's **Docs** tab has a shorter offline version. Changes per version are in
[AUTT_Change_Log.md](AUTT_Change_Log.md).

## Privacy

Audio stays on this computer when you use Parakeet, faster-whisper, or openai-whisper.
The OpenAI API engine is opt-in and requires a separate confirmation at run time.
Model downloads and API transcription are the only intended network operations.
At start-up AUTT blocks its own Python network connections to anything outside this PC;
only an action you start (a download, or the OpenAI engine) opens it, briefly. The window's
WebView2 component is outside that guard. Details and a test you can run:
[Docs/07_Privacy_and_Offline.md](Docs/07_Privacy_and_Offline.md).
