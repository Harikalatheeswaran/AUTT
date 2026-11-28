---
name: autt-docs-writing
description: Use when writing or updating anything under Docs/ or the README - explains AUTT concepts from first principles with Feynman-style analogies and visual diagrams (mermaid, ASCII), grounded in measured numbers, never in guesses.
---

# AUTT docs writing

## Overview

The docs exist so the owner (and any reader) can **learn how and why the app works**, not just how to run it. Two ideas drive every page:

- **First principles:** start from what is physically or logically true (sound is air pressure, a microphone turns it into numbers) and build up one step at a time. No step may use a term that has not been defined yet.
- **Feynman technique:** explain it to a smart friend who has never heard of audio or machine learning. Wherever your explanation stumbles, you have found a gap in your own understanding - go back to the code, run it, and fix the gap before writing on.

**Violating the letter of these rules is violating their spirit.** A pretty page with an unmeasured number is worse than no page.

## When to use

- A new or changed page in `Docs/`.
- README sections that explain *why* (not just a command).
- A change-log entry that needs a design reason.

Not for: code comments, auto-generated API reference.

## The page recipe (in this order, every page)

1. **The question** - one line in the reader's words ("Why does text appear while I am still talking?").
2. **The short answer** - at most two sentences, no jargon.
3. **The picture** - a diagram *before* the paragraphs.
4. **First-principles walk-through** - build up from the ground truth. Bold each term the first time and define it right there.
5. **One analogy** - everyday and concrete. Say where the analogy breaks.
6. **Real numbers** - measured, with the command, the machine and the date. If it was not measured, write "not measured".
7. **What can go wrong** - each failure mode and what the user would *see*.
8. **Try it** - copy-pasteable Windows PowerShell commands. Run them before you publish.
9. **Recap** - three bullets, then one "explain it back" question the reader can use to check themselves.

## Diagram rules

| Show | Use |
|---|---|
| Data moving between parts | `flowchart LR` |
| Who talks to whom over time (JS <-> Python) | `sequenceDiagram` |
| States of the app (loading, ready, recording, stopped) | `stateDiagram-v2` |
| Timelines, buffers, memory layout, anything for a terminal | ASCII art in a fenced `text` block |

- At most 12 nodes per diagram; split it otherwise.
- Label edges with **what flows** ("16 kHz float32 frames"), not "calls".
- Quote node labels that contain punctuation: `A["text (with parens)"]`.
- Do not rely on colour alone; the app has three themes and readers have different screens.
- For the diagrams that matter most, add a short text or ASCII version underneath.
- Before you finish, render every mermaid block (VS Code Markdown preview or GitHub) and say which one you used. Check that every code fence is closed.

## Feynman check (before calling a page done)

- Read it as the smart friend. Any word you would have to look up? Define it or cut it.
- Cover the diagram: does the text still make sense? Cover the text: does the diagram?
- Explain each section in two sentences, out loud. If you cannot, you do not understand it yet.

## AUTT truthfulness rules

- Every number comes from a command you ran (cite the script, e.g. `scripts/bench_latency.py`) or from upstream documentation with a link. **Never from memory.**
- Mark anything not yet checked as `(unverified)`.
- Document only what exists. Planned features are labelled "planned".
- Privacy claims must be testable: link to the check that proves them (`autt doctor`, the offline-proof script).
- Link to code with relative paths. Windows commands go in `powershell` fences.
- Before saying a page is finished, follow `verification-before-completion`: run every command in "Try it" and read the output.

## File conventions

- Folder is `Docs/` (capital D). Files are `NN_Title_With_Underscores.md`; `00_Start_Here.md` is the index.
- One concept per page, about 300 lines at most.
- Start each page with `> Prerequisites:` and end it with a `Next:` link.

## The planned page set

`00_Start_Here` | `01_How_It_Works` (sound -> samples -> VAD -> segments -> text) | `02_pywebview_Explained` (what it is, the two bridges JS <-> Python, why not Streamlit or Pyodide) | `03_Engines_and_Languages` | `04_Latency_Budget` | `05_Themes` | `06_Models_and_Setup` | `07_Privacy_and_Offline` | `08_Troubleshooting`
