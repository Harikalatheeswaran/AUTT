"""How loud is a block of sound, and how is that drawn as one coloured line of text?

Everything here is pure: numbers in, text out. No sound card and no threads, so it is easy to test.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from itertools import groupby

import numpy as np
from rich.text import Text

FLOOR_DB = -60.0  # quieter than this is shown as silence
MEDIUM_FROM_DB = -24.0  # the bar turns yellow here
LOUD_FROM_DB = -9.0  # ...and red here
SPAN_DB = -FLOOR_DB  # the bar covers FLOOR_DB up to 0 dBFS (the loudest a sound card can store)

ZONE_STYLE = {"silent": "dim", "low": "green", "medium": "yellow", "loud": "red"}
ZONE_WORD = {"silent": "SILENT", "low": "LOW", "medium": "MEDIUM", "loud": "LOUD"}
WORD_WIDTH = max(len(word) for word in ZONE_WORD.values())  # every word is padded to this, so the line never jitters
MIN_BAR = 10


def level_db(samples) -> float:
    """The loudness of one block, as RMS in dBFS: 0 is as loud as a sound card can store, FLOOR_DB is silence.

    RMS (root mean square) is the "average strength" of the wave. A plain average would be 0 for any wave that
    swings up and down evenly, so the samples are squared first, then averaged, then the root is taken.
    """
    block = np.asarray(samples, dtype=np.float64).ravel()
    if block.size == 0:
        return FLOOR_DB
    rms = math.sqrt(float(np.mean(block * block)))
    if not math.isfinite(rms) or rms <= 0:
        return FLOOR_DB  # garbage or digital silence: show silence, never crash
    return max(FLOOR_DB, 20.0 * math.log10(rms))


def zone(db: float) -> str:
    if db <= FLOOR_DB:
        return "silent"
    if db < MEDIUM_FROM_DB:
        return "low"
    if db < LOUD_FROM_DB:
        return "medium"
    return "loud"


def _cell_style(index: int, width: int) -> str:
    """A cell's colour belongs to its position, like the printed zones on a hardware VU meter."""
    centre = FLOOR_DB + (index + 0.5) * SPAN_DB / width
    return ZONE_STYLE[zone(centre)]


def draw_bar(level: float, peak: float, width: int) -> list[tuple[str, str]]:
    """One (character, style) per cell: '#' up to the level, '.' after it, and '|' where the peak is held."""
    lit = round((level - FLOOR_DB) * width / SPAN_DB)  # multiply first: no float drift; may fall outside 0..width, which is harmless
    cells = [("#", _cell_style(i, width)) if i < lit else (".", "dim") for i in range(width)]
    if peak > FLOOR_DB:
        peak_cell = min(width - 1, int((peak - FLOOR_DB) * width / SPAN_DB))
        if peak_cell >= lit:  # a peak inside the lit part would be hidden anyway
            cells[peak_cell] = ("|", _cell_style(peak_cell, width))
    return cells


@dataclass(frozen=True)
class Reading:
    """What the meter knows right now. Frozen, so it can be handed from one thread to another safely."""

    level_db: float = FLOOR_DB
    peak_db: float = FLOOR_DB
    max_db: float = FLOOR_DB
    seconds: float = 0.0
    blocks: int = 0
    error: str | None = None


def render_line(reading: Reading, width: int) -> Text:
    """The whole display as one line, kept one column narrower than the console so it can never wrap."""
    if reading.blocks == 0:
        return Text(" opening the device...", style="dim", no_wrap=True, overflow="crop")
    name = zone(reading.level_db)
    style = ZONE_STYLE[name]
    number = f"<{FLOOR_DB:.1f}" if name == "silent" else f"{reading.level_db:6.1f}"
    tail = f" {number} dBFS  "
    bar_width = max(MIN_BAR, width - 1 - len(" []") - len(tail) - WORD_WIDTH)

    line = Text(no_wrap=True, overflow="crop")
    line.append(" [")
    for cell_style, run in groupby(draw_bar(reading.level_db, reading.peak_db, bar_width), key=lambda cell: cell[1]):
        line.append("".join(char for char, _ in run), style=cell_style)
    line.append("]")
    line.append(tail, style=style)
    line.append(f"{ZONE_WORD[name]:<{WORD_WIDTH}}", style=style if name == "silent" else f"bold {style}")
    return line
