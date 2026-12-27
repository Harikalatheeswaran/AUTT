import threading
import time

import numpy as np
import pytest

from level_meter.audio import (
    BLOCK_FRAMES,
    SAMPLE_RATE,
    AudioError,
    Device,
    LevelReader,
    Meter,
    explain,
    list_devices,
    opener,
)
from level_meter.levels import FLOOR_DB


def block(amplitude, frames=BLOCK_FRAMES):
    return np.full((frames, 1), amplitude, dtype=np.float32)  # what soundcard returns: (frames, channels)


def wait_until(predicate, timeout=3.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.005)
    return False


# ---- fakes ------------------------------------------------------------------------------------------------------


class FakeMic:
    def __init__(self, name, id, isloopback=False):
        self.name, self.id, self.isloopback = name, id, isloopback


class FakeSoundcard:
    def __init__(self, mics, default_mic=None, default_speaker=None, broken=False):
        self.mics, self._default_mic, self._default_speaker, self.broken = mics, default_mic, default_speaker, broken
        self.asked_for = None

    def all_microphones(self, include_loopback=False):
        if self.broken:
            raise OSError("COM exploded")
        return [m for m in self.mics if include_loopback or not m.isloopback]

    def default_microphone(self):
        if self._default_mic is None:
            raise OSError("no default microphone")
        return self._default_mic

    def default_speaker(self):
        if self._default_speaker is None:
            raise OSError("no default speaker")
        return type("Speaker", (), {"id": self._default_speaker})()

    def get_microphone(self, id, include_loopback=False):
        self.asked_for = (id, include_loopback)
        return next(m for m in self.mics if m.id == id)


class FakeRecorder:
    def __init__(self, blocks, fail_after=None, delay=0.0):
        self.blocks, self.fail_after, self.delay = list(blocks), fail_after, delay
        self.calls, self.closed = 0, False

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.closed = True

    def record(self, numframes):
        self.calls += 1
        if self.fail_after is not None and self.calls > self.fail_after:
            raise RuntimeError("[Errno -2004287484] 0x88890004: the device was invalidated")
        time.sleep(self.delay)
        return self.blocks.pop(0) if self.blocks else block(0.0, numframes)  # a real device never runs dry


class FakeDevice:
    def __init__(self, blocks=(), **recorder_options):
        self.recorder_obj = FakeRecorder(blocks, **recorder_options)
        self.asked = None

    def recorder(self, samplerate, channels, blocksize):
        self.asked = (samplerate, channels, blocksize)
        return self.recorder_obj


# ---- list_devices ---------------------------------------------------------------------------------------------


def test_microphones_come_first_then_speakers_and_the_defaults_are_marked():
    sc = FakeSoundcard(
        [
            FakeMic("Speakers (Realtek)", "s1", isloopback=True),
            FakeMic("USB Mic", "m2"),
            FakeMic("Laptop Mic", "m1"),
        ],
        default_mic=FakeMic("Laptop Mic", "m1"),
        default_speaker="s1",
    )
    devices = list_devices(sc)
    assert [d.label for d in devices] == ["Laptop Mic", "USB Mic", "Speakers (Realtek)"]
    assert [d.kind for d in devices] == ["microphone", "microphone", "speaker"]
    assert [d.is_default for d in devices] == [True, False, True]
    assert [d.id for d in devices] == ["m1", "m2", "s1"]


def test_a_missing_default_is_not_an_error():
    devices = list_devices(FakeSoundcard([FakeMic("Only Mic", "m1")]))
    assert [d.is_default for d in devices] == [False]


def test_no_devices_at_all_is_a_plain_message():
    with pytest.raises(AudioError, match="No microphone or speaker"):
        list_devices(FakeSoundcard([]))


def test_a_failure_while_listing_is_wrapped_in_an_audio_error():
    with pytest.raises(AudioError, match="Could not list"):
        list_devices(FakeSoundcard([], broken=True))


def test_the_opener_looks_the_device_up_by_id_including_speaker_loopbacks():
    sc = FakeSoundcard([FakeMic("Speakers", "s1", isloopback=True)])
    open_device = opener(Device("Speakers", "speaker", "s1", True), sc)
    assert sc.asked_for is None  # nothing happens until the reader thread calls it
    assert open_device().id == "s1"
    assert sc.asked_for == ("s1", True)


# ---- explain: Windows error codes in words ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("[Errno -2004287484] 0x88890004", "reset"),
        ("COMError 0x8889000a", "exclusive"),
        ("0x80070005 Access is denied", "Privacy"),
    ],
)
def test_known_windows_codes_become_sentences(raw, expected):
    assert expected in explain(RuntimeError(raw))


def test_unknown_errors_keep_their_own_text():
    assert explain(RuntimeError("something odd")) == "something odd"


# ---- Meter: the numbers behind the bar -----------------------------------------------------------------------


def test_a_block_sets_the_level_the_peak_and_the_loudest_so_far():
    meter = Meter()
    meter.feed(block(0.1), now=0.0)
    reading = meter.snapshot()
    assert reading.level_db == pytest.approx(-20.0, abs=0.01)
    assert reading.peak_db == pytest.approx(-20.0, abs=0.01)
    assert reading.max_db == pytest.approx(-20.0, abs=0.01)
    assert reading.blocks == 1
    assert reading.seconds == pytest.approx(BLOCK_FRAMES / SAMPLE_RATE)


def test_the_peak_marker_is_held_then_falls_to_the_current_level():
    meter = Meter(peak_hold_s=1.5)
    meter.feed(block(0.5), now=0.0)  # about -6 dB
    meter.feed(block(0.01), now=1.0)  # still inside the hold time
    held = meter.snapshot()
    assert held.level_db == pytest.approx(-40.0, abs=0.01)
    assert held.peak_db == pytest.approx(-6.02, abs=0.01)
    meter.feed(block(0.01), now=1.6)  # the hold time is over
    assert meter.snapshot().peak_db == pytest.approx(-40.0, abs=0.01)


def test_a_louder_block_moves_the_peak_up_at_once():
    meter = Meter(peak_hold_s=1.5)
    meter.feed(block(0.01), now=0.0)
    meter.feed(block(0.5), now=0.1)
    assert meter.snapshot().peak_db == pytest.approx(-6.02, abs=0.01)


def test_the_loudest_moment_is_never_forgotten():
    meter = Meter(peak_hold_s=0.1)
    meter.feed(block(0.5), now=0.0)
    meter.feed(block(0.01), now=5.0)
    assert meter.snapshot().max_db == pytest.approx(-6.02, abs=0.01)


def test_a_failure_is_stored_with_the_last_reading_kept():
    meter = Meter()
    meter.feed(block(0.1), now=0.0)
    meter.fail("the device is gone")
    reading = meter.snapshot()
    assert reading.error == "the device is gone"
    assert reading.blocks == 1


def test_a_new_meter_reads_as_silence_with_no_blocks():
    reading = Meter().snapshot()
    assert reading.level_db == FLOOR_DB and reading.blocks == 0 and reading.error is None


# ---- LevelReader: the thread that listens ----------------------------------------------------------------------


def test_the_device_is_opened_inside_the_reader_thread_not_in_the_caller():
    seen = {}
    device = FakeDevice()

    def open_device():
        seen["thread"] = threading.current_thread()
        return device

    reader = LevelReader(open_device)
    reader.start()
    assert wait_until(lambda: "thread" in seen)
    reader.stop()
    assert seen["thread"] is not threading.current_thread()
    assert seen["thread"].name == "level-reader"
    assert seen["thread"].daemon is True


def test_it_asks_the_sound_card_for_16_khz_mono():
    device = FakeDevice()
    reader = LevelReader(lambda: device)
    reader.start()
    assert wait_until(lambda: device.asked is not None)
    reader.stop()
    assert device.asked[0] == 16000 and device.asked[1] == 1


def test_readings_arrive_from_the_thread_while_the_caller_is_free():
    device = FakeDevice([block(0.1)] * 5, delay=0.002)
    reader = LevelReader(lambda: device)
    reader.start()
    assert wait_until(lambda: reader.snapshot().blocks >= 5)
    reader.stop()
    assert reader.snapshot().max_db == pytest.approx(-20.0, abs=0.01)


def test_stop_is_prompt_ends_the_thread_and_releases_the_device():
    device = FakeDevice(delay=0.02)
    reader = LevelReader(lambda: device)
    reader.start()
    assert wait_until(lambda: reader.snapshot().blocks >= 2)
    began = time.monotonic()
    reader.stop()
    assert time.monotonic() - began < 1.0
    assert not reader.is_alive()
    assert device.recorder_obj.closed is True


def test_a_device_that_cannot_be_opened_is_reported_not_raised():
    def open_device():
        raise RuntimeError("[Errno -2147024891] 0x80070005")

    reader = LevelReader(open_device)
    reader.start()
    assert wait_until(lambda: reader.snapshot().error is not None)
    assert "Privacy" in reader.snapshot().error
    assert wait_until(lambda: not reader.is_alive())


def test_a_device_that_dies_mid_recording_keeps_what_was_heard_and_says_why():
    device = FakeDevice([block(0.1)] * 3, fail_after=3)
    reader = LevelReader(lambda: device)
    reader.start()
    assert wait_until(lambda: reader.snapshot().error is not None)
    reading = reader.snapshot()
    assert reading.blocks == 3
    assert "reset" in reading.error
    assert device.recorder_obj.closed is True


def test_a_second_start_is_refused():
    reader = LevelReader(lambda: FakeDevice())
    reader.start()
    with pytest.raises(RuntimeError, match="already"):
        reader.start()
    reader.stop()


def test_stop_without_start_is_harmless():
    LevelReader(lambda: FakeDevice()).stop()
