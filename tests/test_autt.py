from __future__ import annotations

import datetime
import sys
import threading
from pathlib import Path

root = Path(__file__).resolve().parent.parent
src_path = root / "src"
if str(src_path) not in sys.path:
    sys.path.insert(0, str(src_path))

from autt.audio import has_max_time_elapsed
from autt.main import format_save_filename


def test_format_save_filename():
    timestamp = datetime.datetime(2026, 7, 19, 15, 42, 7)
    assert format_save_filename(timestamp) == "transcript-20260719-154207.txt"


def test_has_max_time_elapsed_false():
    start_time = 0.0
    assert not has_max_time_elapsed(start_time, 10, current_time=5.0)


def test_has_max_time_elapsed_true():
    start_time = 0.0
    assert has_max_time_elapsed(start_time, 10, current_time=10.0)


def test_stop_event_can_be_set():
    event = threading.Event()
    assert not event.is_set()
    event.set()
    assert event.is_set()
