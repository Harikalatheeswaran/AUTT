# 08 · Troubleshooting: symptom, cause, fix

> Prerequisites: none. Start with `uv run autt doctor`; it answers most questions on this page.

**The question:** Something does not work. Where do I look first?

**The short answer:** Run `uv run autt doctor`. It checks Python, packages, WebView2, the Windows microphone
setting, your audio devices and your models in about three seconds, records nothing and stays offline. Then
find your symptom in the table below.

## The picture

```mermaid
flowchart LR
    P["Problem"] -->|"run"| D["uv run autt doctor"]
    D -->|"MISSING or BLOCKED line"| F["fix that line"]
    D -->|"all OK"| E["uv run autt doctor --engine"]
    E -->|"FAILED"| M["model or engine problem: see 03 and 06"]
    E -->|"OK"| T["find the symptom in the table below"]
```

## What `autt doctor` checks

[doctor.py](../src/autt/doctor.py) prints one line per check:

| Line | What it looks at | Exit code 1 when |
|---|---|---|
| `Python 3.x.y (requires 3.12+)` | the Python running AUTT | older than 3.12 |
| `Package: ...` (11 lines) | each required package can be imported | any is `[MISSING]` or `[FAILED]` |
| `WebView2 Runtime ...` | the Windows registry entry of the WebView2 Runtime | it is missing |
| `Windows microphone permission: ...` | Settings > Privacy & security > Microphone | it says `denied` (`[BLOCKED]`) |
| `Audio devices detected: N` | microphones and speakers AUTT can record from | none found |
| `Model: ...` | each model in the catalog is complete on disk | **no** model at all is downloaded |

`[MISSING]` on a model you do not use is normal. Add `--engine` (Parakeet) or `--engine faster-whisper` to
also load that engine and transcribe one second of silence; add `--wav file.wav` to transcribe a file and
print the text. The doctor never tests the OpenAI engine, because that would send audio online.

## Symptom → cause → fix

| You see | Likely cause | Fix |
|---|---|---|
| "The window needs the Microsoft Edge WebView2 Runtime, which is missing on this PC." | WebView2 is not installed | `winget install --id Microsoft.EdgeWebView2Runtime -e`, or use `uv run autt --cli` |
| "pywebview is not installed." | the environment is incomplete | `uv sync` |
| The window is blank or does not react | a script error in the page | close AUTT, run `$env:AUTT_GUI_DEBUG = "1"; uv run autt` to get the WebView2 developer tools, and read the Console tab |
| Play is greyed out | the model is still loading, or is not downloaded | wait for "Ready", or press **Download** in the panel that appears |
| "... is not installed on this PC." (openai-whisper) | the optional `whisper-legacy` extra is missing | `uv sync --extra whisper-legacy` (about 627 MB); see [06](06_Models_and_Setup.md) |
| "No microphone or speaker was found. Connect one and press Refresh." | no input device | connect one, press Refresh, run the doctor |
| No words appear, but the level meter is flat | wrong input, or Windows blocks the microphone | pick another Input; check the doctor's permission line |
| A message containing "Windows reset the audio device" | `0x88890004`: the device was unplugged, disabled or reconfigured | AUTT reopens it by itself; if it keeps failing, reconnect the device |
| "... another app is using the device exclusively" | `0x8889000a` | close the other app (or turn off its exclusive mode in Windows sound settings) |
| "... the device does not support 16 kHz capture" | `0x88890008` | pick another input |
| "... Windows blocked access to the device" | `0x80070005` | allow microphone access in Windows Settings |
| "“...” stopped delivering sound: ... I tried to reconnect 3 times without success." | the device failed repeatedly | reconnect it and press Play again |
| Text arrives late | a slower engine, an auto-detected language, or a busy PC | use Parakeet for its languages, choose your language instead of Auto ([03](03_Engines_and_Languages.md), [04](04_Latency_Budget.md)) |
| "... does not cover ... Pick ... instead." | the engine does not support that language | pick the engine the message names |
| "The recording reached its ... limit and was stopped." | safety limit: 1 hour in the window, 6 minutes in the CLI | press Play again; in the CLI use `--max-seconds` |
| Build: "access is denied" | `AUTT.exe` or `autt-cli.exe` from the old build is still running | close them and build again |
| Your theme or engine is not remembered | `settings.json` could not be written (the error is printed in the terminal), or it was damaged (AUTT quietly uses the defaults) | check that `%LOCALAPPDATA%\AUTT` is writable; choose your settings again |

## An analogy

The doctor is a car's dashboard check at ignition: all the lights come on, then each goes off when its part
reports in. A light that stays on tells you which part to look at.

Where it breaks: the dashboard does not drive the car. The doctor never records sound, so a microphone that
is detected but silent passes; the level meter in the window is the test for that.

## Real numbers

`uv run autt doctor` on the development laptop, 2026-11-29: exit code 0, 2.8 s. With `--engine`, Parakeet
loaded in 1.8-3.2 s and transcribed the 2.5 s test clip in 0.31-0.34 s (three runs,
[03](03_Engines_and_Languages.md)).

## Where are the logs?

There is no log file. Warnings and errors are printed in the terminal that started AUTT, so start it with
`uv run autt` from a terminal when you want to see them. The packaged `AUTT.exe` has no terminal; when it
cannot start, it shows the message in a Windows message box instead.

## What can go wrong with the checks themselves

- **`UNKNOWN` microphone permission**: Windows did not store the setting where the doctor looks. It does not
  fail the check; test with the level meter.
- **The doctor passes but the window does not open**: run with `AUTT_GUI_DEBUG` as above, and try
  `uv run autt --cli` to rule out the window.

## Try it

```powershell
uv run autt doctor
uv run autt --cli --list-devices
```

The doctor's output on the development laptop is in [00 · Start here](00_Start_Here.md). Listing devices
printed a box titled "Select an audio source" with:

```text
1. 🔊 System speaker (Speakers (Realtek(R) Audio)) (default)
2. 🎙 Microphone Array (Intel® Smart Sound Technology for Digital Microphones) (default)
```

## Recap

- Start with `uv run autt doctor`; fix any `MISSING`, `FAILED` or `BLOCKED` line first.
- Device errors are translated into words, and AUTT reconnects up to 3 times by itself.
- There is no log file; messages go to the terminal that started AUTT.

**Explain it back:** The doctor says everything is OK, but no words appear. What does the doctor not check?

Next: back to [00 · Start here](00_Start_Here.md)
