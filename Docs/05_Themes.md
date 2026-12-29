# 05 · Themes: one page, three colour sets

> Prerequisites: [02 · pywebview explained](02_pywebview_Explained.md) (the window shows an HTML page).

**The question:** How does one click repaint the whole window, and how do we know every theme is readable?

**The short answer:** Every colour in the page is a named variable. A theme is one list of values for those
names; switching theme changes one attribute on the page, and a test checks the contrast of every pair of
colours that sit on top of each other.

## The picture

```mermaid
flowchart LR
    S["settings.json: theme = dark"] -->|"name at start-up"| B["bootstrap()"]
    B -->|"theme name"| A["applyTheme(): html data-theme"]
    D["Theme drop-down"] -->|"new name"| A
    D -->|"set_theme(name)"| P["Python saves settings.json"]
    A -->|"selects one block"| C["themes.css: --bg, --text, --go ..."]
    C -->|"variable values"| U["style.css paints the page"]
```

Text version: the theme name comes from `settings.json` at start-up or from the drop-down. JavaScript writes
it to `<html data-theme="...">`; CSS picks the matching block of variables; every rule in `style.css` uses
only those variables.

## Walk-through from first principles

1. **A colour on screen** is three numbers: red, green and blue, each 0-255, written as hex: `#22E878`.
2. **A CSS variable** (custom property) is a named value, for example `--go: #22E878;`. A rule uses it with
   `background: var(--go);`. Change the value, and every rule that uses the name changes with it.
3. **A theme** in [themes.css](../src/autt/gui/web/themes.css) is one block per name:
   `:root[data-theme="dark"] { --bg: #000000; --text: #EDEDED; ... }`. All three blocks define the same
   24 names; a test fails if one theme misses a name.
4. **Switching** is one line in [app.js](../src/autt/gui/web/app.js):
   `document.documentElement.dataset.theme = name;`. The drop-down then calls Python's `set_theme(name)` so
   the choice is saved in `settings.json` ([06](06_Models_and_Setup.md) shows where).
5. **No flash at start-up.** Two details stop a white flash before the page knows the theme:
   - The native window is created with the theme's background colour, from `BACKGROUNDS` in
     [gui/app.py](../src/autt/gui/app.py). A test checks it equals `--bg` in the CSS.
   - Until a theme is set, `style.css` hides the page (`html:not([data-theme]) body { visibility: hidden; }`).
     If Python has not answered after 1.5 s, the page shows itself in Dark.
6. **Old settings.** Version 2 called the black theme `super-dark`. [settings.py](../src/autt/settings.py)
   reads that name as `dark`. An unknown name falls back to the default, Dark.

### Readable in every theme: the contrast ratio

**Relative luminance** is how bright a colour looks, from 0 (black) to 1 (white). Green counts most because
our eyes are most sensitive to it: `L = 0.2126 R + 0.7152 G + 0.0722 B`, after each channel is converted from
the screen's gamma curve to linear light. The **contrast ratio** between two colours is

```text
(L_lighter + 0.05) / (L_darker + 0.05)        from 1:1 (same colour) to 21:1 (black on white)
```

These are the definitions in [WCAG 2.2](https://www.w3.org/TR/WCAG22/#dfn-contrast-ratio).
[tests/test_themes.py](../tests/test_themes.py) computes them for every theme and requires:

| Pair | Minimum | Why |
|---|---|---|
| Text, muted, draft (grey), danger and ok colours on all three surfaces | 4.5:1 | WCAG level AA for normal text |
| Button text on accent; toast text on toast background | 4.5:1 | Same |
| Microphones and Speakers headings (`--mic`, `--speaker`) on the Input list | 4.5:1 | Same |
| Play/Stop symbol on the green/red button; focus ring on the background | 3:1 | WCAG minimum for graphics and controls |

A further test requires the Light and Dark Play/Stop colours to be at least 25 % more luminous than the
version 2 colours, after the owner asked for brighter buttons.

### Meaning is never colour alone

- Play is a **triangle**, Stop is a **square**: the symbol's shape changes (a CSS `clip-path` animation),
  not only its colour. The button's `aria-label` changes from "Start recording" to "Stop recording".
- Draft text is grey **and italic**, so it differs from final text even for a reader who cannot see grey.
- In the Input list the Microphones heading is cyan and the Speakers heading is amber, but each heading also
  says its name. Green and red were avoided because they already mean Play and Stop.
- The mode badge says "Offline" or "Online: audio leaves this PC" in words.

## The three themes

| Theme | Background | Text | Play | Stop | Extra |
|---|---|---|---|---|---|
| Light | `#F4F6F8` | `#14171C` | `#00C853` | `#FF3B30` | - |
| **Dark** (default) | `#000000` | `#EDEDED` | `#22E878` | `#FF453A` | - |
| Joker | `#0D0A12` | `#ECE6F5` | `#39FF14` | `#FF2E4D` | neon purple `#9D00FF` outlines and glows |

## An analogy

A theatre with labelled light switches. The stage crew never says "make it blue"; the script says "night
lighting". Changing the lighting plan changes every "night" scene at once.

Where it breaks: a theatre can mix lights freely. AUTT's themes must also pass a contrast test, so a pretty
value can still be rejected.

## Real numbers

Contrast ratios computed from `themes.css` with the test's own functions, 2026-11-29:

| Theme | Text on background | Draft (grey) on background | Symbol on Play | Symbol on Stop |
|---|---|---|---|---|
| Light | 16.58 | 5.20 | 8.03 | 5.06 |
| Dark | 17.94 | 6.25 | 12.88 | 6.16 |
| Joker | 16.09 | 6.67 | 14.48 | 5.38 |

Not measured: how the themes look on other screens, or with Windows high-contrast mode.

## What can go wrong

- **A new colour breaks contrast.** `uv run pytest tests\test_themes.py` fails and names the pair, for
  example `--partial on --surface-2: 4.21 < 4.5`.
- **A theme is added only in CSS.** The test fails until `THEMES` in `settings.py` and `BACKGROUNDS` in
  `gui/app.py` know the name too.
- **The window flashes white or black at start.** `BACKGROUNDS` and `--bg` disagree; the test catches it.
- **The theme is not remembered.** `settings.json` could not be written (for example a read-only folder).
  The theme still changes for this session, and the error is printed in the terminal that started AUTT.

## Try it

```powershell
uv run pytest tests\test_themes.py -q
```

Output (2026-11-29):

```text
......                                                                   [100%]
6 passed in 0.18s
```

Compute the ratios yourself with the test's functions:

```powershell
@'
import sys
sys.path.insert(0, "tests")
from test_themes import THEME_TOKENS, contrast

for theme in ("light", "dark", "joker"):
    t = THEME_TOKENS[theme]
    print(f"{theme:<6} text/bg {contrast(t['text'], t['bg']):5.2f}   partial/bg {contrast(t['partial'], t['bg']):5.2f}   "
          f"glyph/go {contrast(t['go-glyph'], t['go']):5.2f}   glyph/stop {contrast(t['stop-glyph'], t['stop']):5.2f}")
'@ | uv run python -
```

```text
light  text/bg 16.58   partial/bg  5.20   glyph/go  8.03   glyph/stop  5.06
dark   text/bg 17.94   partial/bg  6.25   glyph/go 12.88   glyph/stop  6.16
joker  text/bg 16.09   partial/bg  6.67   glyph/go 14.48   glyph/stop  5.38
```

## Recap

- A theme is one block of CSS variables; switching sets `data-theme` on the page.
- The window's first paint uses the same background, so there is no flash.
- A test checks every overlapping colour pair against WCAG contrast minimums.

**Explain it back:** Why does the record button change shape as well as colour?

Next: [06 · Models and setup](06_Models_and_Setup.md)
