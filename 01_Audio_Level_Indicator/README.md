# Level meter

A tiny terminal program that shows **how loud a microphone or a speaker is**, as one coloured line that redraws in place:

```
 [##########################|.......................]  -31.4 dBFS  LOW
 [#################################################.]  -14.2 dBFS  MEDIUM
 [###############################################.###]   -4.0 dBFS  LOUD
```

| Colour | Meaning | Level (dBFS) |
|---|---|---|
| green | LOW | quieter than -24 |
| yellow | MEDIUM | -24 up to -9 |
| red | LOUD | -9 and louder |
| dim dots | SILENT | at or below -60 |

`#` is the loudness right now. `|` is the loudest moment of the last 1.5 seconds (the "peak hold"), and it falls back down after that.

**dBFS** means decibels relative to full scale. 0 is the loudest sound a sound card can store, and every step down is quieter.

## Run it

Windows only (it uses WASAPI through the `soundcard` package). From this folder:

```powershell
uv sync                          # once: installs rich, numpy, soundcard
uv run level-meter               # shows the devices, you pick one (Enter = the Windows default microphone)
uv run level-meter --list        # only shows the devices
uv run level-meter --device 2    # skips the question: listen to device number 2 from the list
uv run level-meter --seconds 10  # stops by itself after 10 seconds (default: until Ctrl+C)
```

Press **Ctrl+C** to stop. The program then prints how long it listened and the loudest moment.

**A speaker** is listed too. Choosing it measures *the sound that speaker is playing right now* (WASAPI loopback), which is handy for watching a video or a call. If nothing is playing, the meter shows SILENT, which is correct.

## Run the tests

```powershell
uv run pytest -q
```

The tests use fake sound cards and fake clocks, so they run in about a second, make no sound and need no microphone.

## A real run (measured)

On the author's PC (Windows, Realtek speakers, Python 3.12), `uv run level-meter --device 2 --seconds 8` listened to the speaker while a 1 kHz tone was played in three steps of 1 second. 137 frames were drawn. The output contained exactly 3 newline characters (the "Listening to..." line, the end of the live line, and the summary), so the meter really did redraw one line in place. The zones appeared in this order: SILENT, LOW, MEDIUM, LOUD, SILENT.

| Tone played (sine, as a digital level) | Meter showed | Zone |
|---|---|---|
| amplitude 0.01 = -43.0 dBFS | -38.6 dBFS | LOW (green) |
| amplitude 0.10 = -23.0 dBFS | -18.6 dBFS | MEDIUM (yellow) |
| amplitude 0.55 = -8.2 dBFS | -6.0 dBFS | LOUD (red) |

The meter read 2 to 4 dB **higher** than the digital level of the tone. The cause was not investigated (it may be how Windows mixes the stereo loopback down to the mono 16 kHz stream the meter asks for). So treat the numbers as a trustworthy *relative* loudness, with the colours as the guide, not as a calibrated measurement.

## How it works

```
 main thread                              level-reader thread (daemon)
 -----------                              ----------------------------
 pick a device                            open the device
 start the reader  ------------------->   loop: record 50 ms  ->  compute dBFS  ->  Meter.feed()
 20 times a second:                                                      |
   Meter.snapshot()  <--- one lock, one small frozen Reading ------------+
   draw one line
 Ctrl+C -> reader.stop() (sets an Event, then joins the thread)
```

- [src/level_meter/levels.py](src/level_meter/levels.py): pure functions. Samples to dBFS, dBFS to zone, zone to coloured cells. No sound card, no threads.
- [src/level_meter/audio.py](src/level_meter/audio.py): finds the devices and runs the listening thread. The `Meter` is the only object the two threads share, and it guards itself with one lock.
- [src/level_meter/app.py](src/level_meter/app.py): the Rich device table, the question, and the single-line live display.

The reader thread never draws and the main thread never touches the sound card, so a slow terminal cannot make the sound card lose audio. A longer explanation of this idea, with diagrams, is in `..\18_Learnings_from_CoPilot\Multithread_Programming.md`.

## Troubleshooting

| You see | Cause and fix |
|---|---|
| `Windows blocked access to the device` | Settings > Privacy & security > Microphone: allow microphone access and let desktop apps use it. |
| `another program is using this device in exclusive mode` | Close the program that holds the device (a call app, a recorder), or switch it off exclusive mode in the sound settings. |
| `Windows reset the audio device` | The device was unplugged, disabled or reconfigured while listening. Run the program again. |
| A speaker always shows SILENT | Nothing is being played through that speaker, or it is muted. Play something and watch the bar move. |
| The line looks broken | Use Windows Terminal or a recent PowerShell window. Very old consoles cannot redraw a line in place. |

Nothing is recorded or saved: each 50 ms block of sound is reduced to one number and then thrown away.
