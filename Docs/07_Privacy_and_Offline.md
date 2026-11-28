# 07 · Privacy and offline: how AUTT keeps your voice on your PC

> Prerequisites: [06 · Models and setup](06_Models_and_Setup.md) (the download is the one online step).

**The question:** How do I know AUTT is not sending my recordings anywhere?

**The short answer:** When AUTT starts, it switches Python's network functions to a guarded version that
refuses every address outside your own PC. Only an action you start yourself (a model download, or the
optional OpenAI engine after you confirm it) can open a door, and the door closes when the action ends.

## The picture

```mermaid
flowchart LR
    S["AUTT starts"] -->|"offline.enforce()"| G["guard on Python sockets"]
    C["any code: connect(host)"] -->|"host name or address"| G
    G -->|"127.0.0.1, ::1, localhost"| L["allowed: the window's local page"]
    G -->|"any other host"| B["NetworkBlocked error"]
    U["you start a download"] -->|"allow_network(reason)"| O["door open for this action"]
    O -->|"action ends"| G
```

## Walk-through from first principles

1. **A network connection** starts with a program asking the operating system to connect to an address.
   In Python almost every library (requests, urllib, the Hugging Face library) ends up in a few functions of
   the built-in `socket` module: `socket.connect`, `connect_ex`, `getaddrinfo` (name lookup) and
   `gethostbyname`.
2. **The guard.** `offline.enforce()` in [offline.py](../src/autt/offline.py) replaces those four functions
   with versions that first call `check_host(host)`. Both `uv run autt` ([main.py](../src/autt/main.py)) and
   the window ([gui/app.py](../src/autt/gui/app.py)) call it at start-up.
3. **Loopback** means "this same PC": `127.0.0.1`, `::1`, `localhost`. It is always allowed, because the
   window's page is served by a small web server inside AUTT on loopback
   ([02](02_pywebview_Explained.md)).
4. **Every other host** raises `NetworkBlocked`, an `OSError`, before any packet is sent. Libraries already
   treat `OSError` as "no network", so they fail politely.
5. **Hugging Face flags.** `enforce()` also sets `HF_HUB_OFFLINE=1` (use local files only) and
   `HF_HUB_DISABLE_TELEMETRY=1`, and updates the library if it is already loaded.
6. **The door.** `with offline.allow_network("download parakeet-v3-int8"):` lifts the guard for the code
   inside the `with` block and records the reason with the time (the last 50 reasons are kept). When the block
   ends, even with an error, the guard is back. The About tab shows the most recent reason.

### Who may open the door

| Action | Where | You confirm by |
|---|---|---|
| Model download | `models.download` | `[y/N]` in `autt setup`, or the Download button |
| OpenAI API engine | [engines/openai_api.py](../src/autt/engines/openai_api.py) | a dialog every time you pick it |
| Building the app (in a separate program) | the build dialog | starting the build; it is recorded, AUTT itself stays offline |

### The optional online engine

- Needs the `OPENAI_API_KEY` environment variable. AUTT never writes the key to a file.
- Asks for confirmation each time you pick it, and is never saved as your default engine.
- While it is selected, the badge at the top says **"Online: audio leaves this PC"** instead of "Offline".

### What the guard does not cover

The guard lives inside the Python process. It does not cover programs that open their own connections, most
importantly the **WebView2** browser engine that draws the window. AUTT's page loads nothing from the
internet, but WebView2's own behaviour was not measured. A script that watches every process AUTT starts
(`scripts/offline_proof.ps1`) is **planned**.

## An analogy

A house where every outside door is locked from the inside. To go out, you unlock one door, walk through,
and it locks behind you; a note by the door says who went out and when. Rooms inside the house (loopback)
stay open.

Where it breaks: the lock only covers doors that Python built. A window that another builder installed
(WebView2) is not covered by this lock.

## Real numbers

- `uv run pytest tests\test_offline.py`: 25 tests, all passed (2026-11-29). They check, without touching the
  network, that outside hosts are blocked, loopback works, the door closes after errors and nested blocks,
  and reasons are recorded.
- Spike S6 (2026-11-28): Parakeet loaded and transcribed 3 times with every socket call blocked; **0
  connection attempts**.
- Not measured: connections made by WebView2 or other non-Python code.

## What can go wrong

- **"AUTT is offline, so it did not connect to '...'"**: a library tried to go online by itself. That is
  the guard working; if it blocks something you need, it is a bug worth reporting.
- **A model is missing.** AUTT will not fetch it silently; the window shows a Download button and the CLI
  prints the `setup` command.
- **The OpenAI engine says no key.** Set `OPENAI_API_KEY` in the terminal or Windows settings and restart AUTT.

## Try it

Try to connect to a website and to this PC with the guard on:

```powershell
@'
import socket
from autt import offline

offline.enforce()
for host in ("example.com", "127.0.0.1"):
    try:
        socket.create_connection((host, 80), timeout=2).close()
        print(host, "-> connected")
    except offline.NetworkBlocked as exc:
        print(host, "-> blocked:", exc)
    except OSError as exc:
        print(host, "-> allowed by AUTT, but nothing answered:", type(exc).__name__)
'@ | uv run python -
```

Output (2026-11-29):

```text
example.com -> blocked: AUTT is offline, so it did not connect to 'example.com'. Online access is only allowed for downloads and options you start yourself.
127.0.0.1 -> allowed by AUTT, but nothing answered: TimeoutError
```

`example.com` is refused before any lookup; `127.0.0.1` passes the guard (nothing listens on port 80 there,
so the connection itself times out). Then run the guard's tests:

```powershell
uv run pytest tests\test_offline.py -q
```

```text
.........................                                                [100%]
25 passed in 0.23s
```

## Recap

- At start-up AUTT replaces Python's connect and lookup functions with guarded ones.
- Only loopback and actions you start yourself get through, and each one is recorded.
- WebView2 is outside the guard; a whole-process check is planned.

**Explain it back:** Why is loopback allowed, and why does that not let your audio leave the PC?

Next: [08 · Troubleshooting](08_Troubleshooting.md)
