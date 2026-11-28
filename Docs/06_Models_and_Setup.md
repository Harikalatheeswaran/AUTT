# 06 · Models and setup: what `uv sync` does and where the models go

> Prerequisites: [03 · Engines and languages](03_Engines_and_Languages.md) (engine vs model).

**The question:** Why does `uv sync` not download the speech models, and where do they end up?

**The short answer:** `uv sync` installs Python code (about 333 MB); the models are 145-671 MB each, too big for
Git and not needed by everyone. `uv run autt setup` (or the Download button) fetches the models you choose,
once, into your user folder.

## The picture

```mermaid
flowchart TD
    G["git clone"] -->|"code only, no models"| R["AUTT folder"]
    R -->|"uv sync reads uv.lock"| V[".venv: Python packages"]
    V -->|"uv run autt setup"| D["download (the only online step)"]
    D -->|"files into folder.partial"| P["check every required file"]
    P -->|"rename"| M["%LOCALAPPDATA%\AUTT\models"]
    M -->|"loaded offline"| A["AUTT window or CLI"]
```

## Walk-through from first principles

### Code and models are different things

- **Code** is the instructions: AUTT's own files plus the libraries it uses (numpy, onnxruntime, pywebview...).
- A **model** is a large file of learned numbers ([03](03_Engines_and_Languages.md)). Code without a model
  cannot transcribe; a model without code is just data.

### `uv sync`: the code

1. [pyproject.toml](../pyproject.toml) lists the packages AUTT needs, without exact versions.
2. **`uv.lock`** records the exact version and checksum of every package, so every PC gets the same set.
3. `uv sync` creates `.venv` (a private Python environment inside the project folder) and installs exactly
   what the lock file says. On the development laptop `.venv` is 333 MB (without torch).
4. **Extras** are optional package sets. `whisper-legacy` adds openai-whisper and torch (about 627 MB, the
   app's estimate): `uv sync --extra whisper-legacy`. Careful: a later plain `uv sync` removes extras again
   (spike S5), so repeat `--extra whisper-legacy` whenever you sync.
5. **Dependency groups** are packages for developers. The `build` group (PyInstaller, Pillow) is installed
   only by `uv run --group build ...`.

### Why the models are not in Git

GitHub warns about files over 50 MiB, blocks files over 100 MiB and recommends keeping a repository under
1 GB ([GitHub docs](https://docs.github.com/en/repositories/working-with-files/managing-large-files/about-large-files-on-github)).
Parakeet alone is 671 MB. Every clone would also download models the user never uses.

### `autt setup`: the models

[setup_cmd.py](../src/autt/setup_cmd.py) and [models.py](../src/autt/models.py) do this:

1. Show the model's size, where it comes from and its licence, say that this is the only step that uses the
   internet, and ask `[y/N]` (skip the question with `--yes`).
2. Check free disk space: the model's size × 1.15. If there is less, stop with a message.
3. Turn the offline guard off **only for this download** (`offline.allow_network("download ...")`, see
   [07](07_Privacy_and_Offline.md)).
4. Download into `<model>.partial`. Hugging Face models are fetched file by file. The openai-whisper models are
   one file from OpenAI's server, checked against a SHA-256 checksum.
5. Check that every required file exists and is not empty.
6. Rename `<model>.partial` to `<model>`. Only a complete model has the final name, so "downloaded" can be
   trusted: a half-finished download never looks finished.

If the download stops, the message says to run the same command again. Whether a Hugging Face download then
reuses the files already in `.partial` was not tested (unverified).

### Where everything lives

| What | Default place | Change it with |
|---|---|---|
| Speech models | `%LOCALAPPDATA%\AUTT\models` | `AUTT_MODELS_DIR` |
| Settings (`settings.json`) | `%LOCALAPPDATA%\AUTT` | `AUTT_DATA_DIR` (also moves models) |
| Saved recordings | `AUTT\Audio` in the project folder (a packaged app: `%LOCALAPPDATA%\AUTT\Audio`) | `AUTT_AUDIO_DIR` |
| Models inside a packaged app | `models` next to `AUTT.exe`, read-only, looked at first | Choose them in the build dialog |

All of these come from [paths.py](../src/autt/paths.py) at run time; no folder is written into the code.
The window shows them as short labels such as `AUTT/models`, never as full paths.

### Planned

- Installing openai-whisper from inside the window (the window shows the command for now): **planned**.
- One script (`initialize.ps1`) that runs `uv sync`, `autt setup` and the checks in one go: **planned**.

## An analogy

A music app and its songs. Installing the app does not download every album; you pick the albums you want,
once, and they play offline.

Where it breaks: a song that stopped halfway still plays its first half. A model that stopped halfway is
useless, so AUTT keeps it under the `.partial` name until it is complete.

## Real numbers

Development laptop, 2026-11-29.

| Item | Size |
|---|---|
| `.venv` after `uv sync` (no torch) | 333 MB |
| `parakeet-v3-int8` | 670,619,803 bytes (671 MB) |
| `faster-whisper-small` | 486,212,372 bytes (486 MB) |
| `faster-whisper-base` | 147,882,941 bytes (148 MB, catalog value) |
| `openai-whisper-small` / `-base` | 483,617,219 / 145,262,807 bytes (catalog values) |
| Voice detector `silero_vad_v6.onnx` (ships with faster-whisper) | 1,245,151 bytes |

Download time depends on your connection. In spike S6 (2026-11-28) Parakeet's 670.6 MB took 3 min 12 s on the
development laptop's connection; other downloads were not timed.

## What can go wrong

- **"Not enough free disk space for ..."**: free the amount shown, or point `AUTT_MODELS_DIR` at another drive.
- **"Could not download ...: ... Run the same command again ..."**: no internet or the server failed.
- **"... the checksum does not match ..."** (openai-whisper): the file was damaged in transit; run again.
- **"... could not move it into place ..."**: another program has the models folder open; close it and retry.
- **openai-whisper disappeared after `uv sync`**: run `uv sync --extra whisper-legacy`.

## Try it

```powershell
uv run autt setup --list
```

Output (2026-11-29; the user name in the path is replaced by `%LOCALAPPDATA%`):

```text
Models are stored in %LOCALAPPDATA%\AUTT\models
  parakeet-v3-int8         671 MB  downloaded      Parakeet V3 (int8)
  faster-whisper-small     486 MB  downloaded      faster-whisper small
  faster-whisper-base      148 MB  not downloaded  faster-whisper base (smaller, less accurate)
  openai-whisper-small     484 MB  not downloaded  openai-whisper small
  openai-whisper-base      145 MB  downloaded      openai-whisper base (smaller, less accurate)
```

Download one model (asks first; this is the only command that goes online):

```powershell
uv run autt setup --model faster-whisper-base
```

## Recap

- `uv sync` installs code from `uv.lock`; models are separate and chosen by you.
- A download is checked, then renamed, so a partial model never looks complete.
- Every folder comes from `paths.py` and can be moved with an environment variable.

**Explain it back:** Why is the rename at the end of a download, and not at the start?

Next: [07 · Privacy and offline](07_Privacy_and_Offline.md)
