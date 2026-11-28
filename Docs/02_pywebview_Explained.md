# 02 · pywebview explained

> Prerequisites: [01 · How it works](01_How_It_Works.md). Knowing that a web page is HTML (structure),
> CSS (looks) and JavaScript (behaviour) helps, but each is explained below.

**The question:** How can a Python program have a web-page window, and how do the page and Python talk?

**The short answer:** pywebview opens a normal Windows window and puts Microsoft's Edge browser engine inside
it. The page and Python talk over two one-way bridges: the page calls Python methods, and Python pushes
events into the page.

## The picture

```mermaid
flowchart LR
    P["Python: AUTT"] -->|"create_window(index.html, js_api=Api)"| W["pywebview"]
    W -->|"hosts"| E["WebView2: Edge engine"]
    E -->|"draws"| H["index.html + style.css + app.js"]
    H -->|"bridge 1: pywebview.api.start_recording()"| P
    P -->|"bridge 2: evaluate_js autt.receive(events)"| H
```

## Walk-through from first principles

### What a webview is

A **browser engine** is the part of a browser that turns HTML, CSS and JavaScript into pixels. A **webview**
is that engine without the browser around it: no address bar, no tabs, just the page inside your own window.
On Windows the engine is **WebView2**, the same engine as Microsoft Edge, installed as a shared Windows
component (`[OK] WebView2 Runtime 158.0.4370.45` in `autt doctor`).

**pywebview** is a Python library that creates the native window (WinForms on Windows) and puts WebView2
inside it ([pywebview guide](https://pywebview.flowrl.com/guide/)). It also ships a small built-in web server.
AUTT's page is served from `http://127.0.0.1:<random port>`, an address that never leaves the computer
(**loopback**). Because of that, the page counts as a **secure context**, which the browser requires before it
lets a page write to the clipboard. That is how **Copy all** works (spike S2).

### How AUTT opens the window

[gui/app.py](../src/autt/gui/app.py) does this, in order:

1. `offline.enforce()`: turn on the network guard ([07](07_Privacy_and_Offline.md)).
2. Check that WebView2 is installed; if not, print the install command and suggest `--cli`.
3. Load the settings and create `Api`, the object the page may call.
4. `webview.create_window(...)`: 1080 × 720, at least 560 × 600, with the theme's background colour so the
   window never flashes white before the page paints, and `text_select=True` so the transcript can be selected.
5. Start the event pump (bridge 2) and **preload the model in the background**, so it is ready before Play.
6. `webview.start(gui="edgechromium", private_mode=True)`: show the window and wait until it closes.

### Bridge 1: the page calls Python

`create_window(..., js_api=api)` makes every **public** method of the `Api` object
([gui/api.py](../src/autt/gui/api.py)) appear in JavaScript as `window.pywebview.api.<name>(...)`. The call
returns a **Promise** (a JavaScript "answer later" object). pywebview runs the Python method on a new thread
and resolves the Promise with its return value, which must be JSON (text, numbers, lists, dictionaries).

Because *everything* public is exposed, all of `Api`'s internal state starts with an underscore on purpose.

### Bridge 2: Python pushes events into the page

Python can run JavaScript in the page with `window.evaluate_js("...")`. AUTT never calls it from the engine
thread. Instead, every part of AUTT drops events into one queue (the **outbox**), and one **pump thread**
delivers them in batches:

```mermaid
sequenceDiagram
    participant JS as Page (app.js)
    participant Api as Api (Python)
    participant S as Engine thread
    participant P as Pump thread
    JS->>Api: pywebview.api.bootstrap()
    Api-->>JS: settings, devices, engines (Promise)
    JS->>Api: pywebview.api.start_recording()
    Api-->>JS: ok, device, language (Promise)
    S->>P: partial / final events (outbox queue)
    P->>JS: evaluate_js: autt.receive([up to 200 events])
    JS->>JS: grey text, then locked sentence
    JS->>Api: pywebview.api.stop_recording()
    S->>P: stopped event
    P->>JS: autt.receive([stopped])
```

Details from the code:

- The pump waits up to 0.05 s for the first event, then takes everything else waiting, up to **200 events**,
  and sends them in one `evaluate_js` call. The level meter value is added at most every **0.1 s**.
- The pump sends nothing until the page has called `bootstrap()`, so no event is lost while the page loads.
  The page itself waits for pywebview's `pywebviewready` event before calling Python.
- `evaluate_js` does not wait for a Promise to finish, so AUTT uses it only to *deliver* events, never to ask
  the page a question (spike S2).

Why one pump? A busy or slow window can then never delay transcription: the engine thread only puts an item
in a queue and carries on.

### Why pywebview, not Streamlit or Pyodide

The owner chose pywebview on 2026-11-28 ([design plan](../Agent/Plans/AUTT_v2_Design_and_Plan.md)). The
reasoning (a design argument, not a measurement):

| Option | How it works | Fit for AUTT |
|---|---|---|
| **Streamlit** | Starts a local server and opens a browser tab. "When something must be updated on the screen, Streamlit reruns your entire Python script from top to bottom" ([Streamlit docs](https://docs.streamlit.io/get-started/fundamentals/main-concepts)). | A recording is one long-running job on two threads that must push text every second. A rerun-the-script model works against that, and the result lives in a browser tab, not an app window. |
| **Pyodide** | "A port of CPython to WebAssembly", running Python inside the browser ([Pyodide docs](https://pyodide.org/en/stable/)). | Python would run in the browser's sandbox, with only the packages ported to WebAssembly and only Web APIs to reach the computer. AUTT's capture (Windows WASAPI, including speaker loopback) and its native engines (onnxruntime, CTranslate2) run as normal Windows programs. |
| **pywebview** | A native window with WebView2 inside; normal Python behind it. | Full Python and native libraries in the back, HTML/CSS for a modern look in the front, and no browser tab. |

## An analogy

A shop window. The display (the web page) is what customers see and touch. Behind the wall is the workshop
(Python). Two hatches connect them: customers post order slips through one (bridge 1), and one runner carries
finished items out through the other in batches (bridge 2), so the workers never stop to walk to the front.

Where it breaks: a real hatch can pass anything. These hatches pass only JSON: text, numbers, true/false,
lists and dictionaries, never Python objects.

## Real numbers

| What | Value | Source |
|---|---|---|
| `evaluate_js`, Python → page | 20 calls in 13-17 ms | spike S2, 2026-11-28 |
| Window open → closed (test window) | 3.9 s | spike S2, 2026-11-28 |
| Pump batch | up to 200 events; first wait up to 0.05 s | [gui/api.py](../src/autt/gui/api.py) |
| Level meter | at most every 0.1 s | `LEVEL_INTERVAL_S` |
| Time from an event to the text on screen in the real window | not measured (a latency harness is planned) | - |

## What can go wrong

- **"The window needs the Microsoft Edge WebView2 Runtime"**: install it with
  `winget install --id Microsoft.EdgeWebView2Runtime -e`, or use `uv run autt --cli`.
- **A blank or broken window**: set `AUTT_GUI_DEBUG=1` before `uv run autt` to open the browser's developer
  tools and read the JavaScript console ([08](08_Troubleshooting.md)).
- **Copy all fails in the page**: AUTT then copies through Python (`copy_text`) instead (spike S2).

## Try it

List the Python methods the page is allowed to call (this does not open a window):

```powershell
@'
import inspect
from autt.gui.api import Api

public = [name for name, _ in inspect.getmembers(Api, inspect.isfunction) if not name.startswith("_")]
print(len(public), "methods the page can call:")
print(", ".join(public))
'@ | uv run python -
```

Output (2026-11-29):

```text
18 methods the page can call:
bootstrap, build_info, cancel_build, copy_text, download_model, info, list_devices, open_folder, pick_icon, save_audio, save_transcript, select_device, select_engine, select_language, set_theme, start_build, start_recording, stop_recording
```

## Recap

- pywebview = a native window + the Edge engine (WebView2) + a loopback web server.
- Page → Python: `window.pywebview.api.<method>()` returns a Promise. Python → page: one pump thread batches
  events into `autt.receive([...])`.
- The engine thread never waits for the window.

**Explain it back:** Why must every piece of internal state in `Api` start with an underscore?

Next: [03 · Engines and languages](03_Engines_and_Languages.md)
