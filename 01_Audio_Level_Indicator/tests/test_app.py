import io
import re

import pytest
from rich.console import Console

from level_meter import app
from level_meter.audio import AudioError, Device
from level_meter.levels import FLOOR_DB, Reading

DEVICES = [
    Device("Laptop Mic", "microphone", "m1", True),
    Device("USB Mic", "microphone", "m2", False),
    Device("Speakers (Realtek)", "speaker", "s1", True),
]

ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def make_console(width=70):
    return Console(
        file=io.StringIO(), force_terminal=True, width=width, color_system="standard", legacy_windows=False, no_color=False
    )


def text_of(console):
    return console.file.getvalue()


class FakeClock:
    def __init__(self):
        self.t = 0.0

    def now(self):
        return self.t

    def sleep(self, seconds):
        self.t += seconds


class FakeReader:
    def __init__(self, readings):
        self.readings = list(readings)
        self.started = self.stopped = False

    def start(self):
        self.started = True

    def stop(self):
        self.stopped = True

    def snapshot(self):
        return self.readings.pop(0) if len(self.readings) > 1 else self.readings[0]


def reading(db, **extra):
    return Reading(level_db=db, peak_db=db, max_db=db, seconds=1.0, blocks=20, **extra)


def answers(monkeypatch, *replies):
    queue = list(replies)
    monkeypatch.setattr("builtins.input", lambda *args, **kwargs: queue.pop(0))


# ---- command line ---------------------------------------------------------------------------------------------


def test_defaults_are_a_menu_and_no_time_limit():
    args = app.parse_args([])
    assert args.list is False and args.device is None and args.seconds is None


def test_the_three_options():
    args = app.parse_args(["--list"])
    assert args.list is True
    args = app.parse_args(["--device", "2", "--seconds", "3.5"])
    assert args.device == 2 and args.seconds == 3.5


# ---- the menu -------------------------------------------------------------------------------------------------


def test_the_table_numbers_every_device_names_its_type_and_marks_the_defaults():
    console = make_console(width=90)
    app.print_devices(console, DEVICES)
    shown = ANSI.sub("", text_of(console))
    for name in ("Laptop Mic", "USB Mic", "Speakers (Realtek)"):
        assert name in shown
    assert "Microphone" in shown and "Speaker" in shown
    lines = [line for line in shown.splitlines() if "Laptop Mic" in line]
    assert "1" in lines[0] and "yes" in lines[0].lower()
    usb = [line for line in shown.splitlines() if "USB Mic" in line][0]
    assert "yes" not in usb.lower()


def test_a_device_given_on_the_command_line_skips_the_question(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("it asked a question it did not need to ask")

    monkeypatch.setattr("builtins.input", refuse)
    assert app.choose_device(make_console(), DEVICES, requested=3) is DEVICES[2]


@pytest.mark.parametrize("requested", [0, 4, -1])
def test_a_device_number_that_is_not_in_the_list_says_which_numbers_are(requested):
    with pytest.raises(app.UsageError, match="1 to 3"):
        app.choose_device(make_console(), DEVICES, requested=requested)


def test_pressing_enter_picks_the_default_microphone(monkeypatch):
    answers(monkeypatch, "")
    assert app.choose_device(make_console(), DEVICES, requested=None) is DEVICES[0]


def test_typing_a_number_picks_that_device(monkeypatch):
    answers(monkeypatch, "2")
    assert app.choose_device(make_console(), DEVICES, requested=None) is DEVICES[1]


def test_a_wrong_answer_is_asked_again(monkeypatch):
    answers(monkeypatch, "banana", "9", "3")
    assert app.choose_device(make_console(), DEVICES, requested=None) is DEVICES[2]


def test_with_no_default_microphone_the_default_speaker_is_offered(monkeypatch):
    answers(monkeypatch, "")
    devices = [Device("Mic", "microphone", "m", False), Device("Speakers", "speaker", "s", True)]
    assert app.choose_device(make_console(), devices, requested=None) is devices[1]


def test_with_no_default_at_all_the_first_device_is_offered(monkeypatch):
    answers(monkeypatch, "")
    devices = [Device("Mic A", "microphone", "a", False), Device("Mic B", "microphone", "b", False)]
    assert app.choose_device(make_console(), devices, requested=None) is devices[0]


# ---- the live line ---------------------------------------------------------------------------------------------


def run(readings, seconds=0.2, console=None, sleep=None):
    clock = FakeClock()
    console = console or make_console()
    reader = FakeReader(readings)
    final = app.run_meter(console, reader, seconds=seconds, fps=20, sleep=sleep or clock.sleep, clock=clock.now)
    return console, reader, final


def test_the_meter_redraws_one_line_in_place_and_ends_with_one_newline():
    console, reader, _final = run([reading(-45), reading(-20), reading(-20), reading(-4), reading(-4)])
    out = text_of(console)
    frames = [ANSI.sub("", chunk) for chunk in out.split("\r") if "dBFS" in chunk]
    assert len(frames) >= 4
    widths = {len(frame.rstrip("\n")) for frame in frames}  # only Rich's closing newline is removed, not the padding
    assert len(widths) == 1  # LOW, MEDIUM and LOUD are padded alike: no jitter
    assert widths.pop() <= 69  # a 70-column console: the last column is never used, so the line cannot wrap
    assert out.count("\n") == 1
    assert reader.started and reader.stopped


def test_green_for_low_yellow_for_medium_red_for_loud_appear_in_the_output():
    console, _reader, _final = run([reading(-45), reading(-20), reading(-4), reading(-4), reading(-4)])
    out = text_of(console)
    assert "\x1b[32m" in out  # green
    assert "\x1b[33m" in out  # yellow
    assert re.search(r"\x1b\[(?:1;)?31m", out)  # (bold) red


def test_it_returns_the_last_reading_for_the_summary():
    _console, _reader, final = run([reading(-45), reading(-4)])
    assert final.level_db == -4


def test_ctrl_c_ends_the_meter_cleanly_and_still_stops_the_reader():
    def interrupt(_seconds):
        raise KeyboardInterrupt

    console, reader, _final = run([reading(-20)], seconds=None, sleep=interrupt)
    assert reader.stopped
    assert text_of(console).count("\n") == 1  # the line was finished, not left half drawn


def test_a_failed_device_ends_the_meter_at_once():
    failed = Reading(level_db=-20, blocks=3, error="the device is gone")
    _console, reader, final = run([reading(-20), failed], seconds=None)
    assert final.error == "the device is gone"
    assert reader.stopped


# ---- main -------------------------------------------------------------------------------------------------------


def run_main(argv, *, readings=None, devices=lambda: DEVICES, created=None):
    console = make_console()
    clock = FakeClock()

    def make_reader(device):
        if created is not None:
            created.append(device)
        return FakeReader(readings or [reading(-20)])

    code = app.main(argv, console=console, devices_fn=devices, make_reader=make_reader, sleep=clock.sleep, clock=clock.now)
    return code, ANSI.sub("", text_of(console))


def test_list_prints_the_table_and_does_not_listen():
    created = []
    code, shown = run_main(["--list"], created=created)
    assert code == 0 and created == []
    assert "Laptop Mic" in shown


def test_a_normal_run_names_the_device_and_prints_a_summary():
    created = []
    code, shown = run_main(["--device", "2", "--seconds", "0.2"], readings=[reading(-12), reading(-6)], created=created)
    assert code == 0
    assert created == [DEVICES[1]]
    assert "USB Mic" in shown
    assert "Ctrl+C" in shown
    assert "Loudest" in shown and "-6.0" in shown


def test_a_bad_device_number_exits_with_2_and_a_sentence():
    code, shown = run_main(["--device", "9"])
    assert code == 2
    assert "1 to 3" in shown


@pytest.mark.parametrize("value", ["0", "-2"])
def test_a_time_limit_that_is_not_above_zero_exits_with_2_before_opening_anything(value):
    created = []
    code, shown = run_main(["--device", "1", "--seconds", value], created=created)
    assert code == 2
    assert "--seconds" in shown
    assert created == []


def test_no_devices_exits_with_1_and_the_reason():
    def none_found():
        raise AudioError("No microphone or speaker was found.")

    code, shown = run_main([], devices=none_found)
    assert code == 1
    assert "No microphone or speaker was found." in shown


def test_a_device_failure_exits_with_1_and_shows_the_cause():
    failed = Reading(level_db=-20, blocks=3, error="Windows reset the audio device")
    code, shown = run_main(["--device", "1"], readings=[failed])
    assert code == 1
    assert "Windows reset the audio device" in shown


def test_ctrl_c_at_the_question_is_a_quiet_exit(monkeypatch):
    def interrupt(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr("builtins.input", interrupt)
    code, _shown = run_main([])
    assert code == 130


def test_a_silent_run_says_nothing_was_heard():
    silent = Reading(level_db=FLOOR_DB, peak_db=FLOOR_DB, max_db=FLOOR_DB, seconds=1.0, blocks=20)
    code, shown = run_main(["--device", "3", "--seconds", "0.2"], readings=[silent])
    assert code == 0
    assert "nothing" in shown.lower()
