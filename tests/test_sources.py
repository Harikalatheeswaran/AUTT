from __future__ import annotations

import threading
import time

import numpy as np
import pytest

from autt.audio import AudioDeviceOption, AudioError
from autt.sources import AudioUnavailable, FakeSource, SoundcardSource
from autt.sources.base import FRAME


class FakeRecorder:
    """Behaves like soundcard's recorder: a context manager whose record() returns a (frames, channels) block."""

    def __init__(self, value=0.25, fail_after=None):
        self.value, self.fail_after, self.calls, self.entered, self.exited = value, fail_after, 0, False, False
        self._buffer = np.zeros((FRAME, 1), dtype=np.float32)  # reused on every call, like a real driver buffer

    def __enter__(self):
        self.entered = True
        return self

    def __exit__(self, *exc):
        self.exited = True

    def record(self, numframes):
        if self.fail_after is not None and self.calls >= self.fail_after:
            raise RuntimeError("Error 0x88890004")
        self.calls += 1
        self._buffer[:] = self.value * self.calls
        time.sleep(0.001)
        return self._buffer


class FakeMic:
    def __init__(self, recorder=None, open_error=None):
        self.rec = recorder or FakeRecorder()
        self.open_error = open_error
        self.asked = None

    def recorder(self, samplerate, channels=None, blocksize=None):
        self.asked = {"samplerate": samplerate, "channels": channels, "blocksize": blocksize}
        if self.open_error:
            raise self.open_error
        return self.rec


def resolver_for(mic, kind="microphone"):
    return lambda source, device_option=None, **_: (mic, 2, 48000, kind)


MIC = AudioDeviceOption("USB Mic", "M", "microphone", "mic-1", 1, 48000)
SPEAKER = AudioDeviceOption("System speaker (Speakers)", "S", "system", "spk-1", 2, 48000)


def take(source, count):
    frames = source.frames()
    got = [next(frames) for _ in range(count)]
    return frames, got


def test_it_asks_windows_for_16_khz_mono_so_no_resampling_code_is_needed():
    mic = FakeMic()
    source = SoundcardSource(MIC, resolver=resolver_for(mic))
    frames, got = take(source, 2)
    assert (mic.asked["samplerate"], mic.asked["channels"]) == (16000, 1)
    assert all(f.shape == (FRAME,) and f.dtype == np.float32 for f in got)
    source.close()
    list(frames)


def test_every_frame_is_its_own_copy_because_the_driver_buffer_is_reused():
    mic = FakeMic()
    source = SoundcardSource(MIC, resolver=resolver_for(mic))
    frames, (first, second, third) = take(source, 3)
    assert (first[0], second[0], third[0]) == pytest.approx((0.25, 0.5, 0.75))
    source.close()
    list(frames)


def test_close_from_another_thread_ends_the_frames_and_releases_the_device():
    mic = FakeMic()
    source = SoundcardSource(MIC, resolver=resolver_for(mic))
    seen = []
    worker = threading.Thread(target=lambda: seen.extend(source.frames()))
    worker.start()
    while mic.rec.calls < 3:
        time.sleep(0.005)
    source.close()
    worker.join(timeout=2)
    assert not worker.is_alive() and len(seen) >= 3
    assert mic.rec.entered and mic.rec.exited


def test_closing_before_the_first_frame_never_opens_the_device():
    mic = FakeMic()
    source = SoundcardSource(MIC, resolver=resolver_for(mic))
    source.close()
    assert list(source.frames()) == [] and mic.asked is None


def test_a_missing_microphone_is_explained_in_plain_words():
    def missing(source, device_option=None, **_):
        raise AudioError("Unable to access the selected audio device.")

    with pytest.raises(AudioUnavailable) as caught:
        next(SoundcardSource(MIC, resolver=missing).frames())
    message = str(caught.value)
    assert "USB Mic" in message and "Privacy" in message and "Microphone" in message


def test_a_speaker_that_cannot_be_captured_does_not_talk_about_the_microphone_setting():
    mic = FakeMic(open_error=OSError("exclusive mode"))
    with pytest.raises(AudioUnavailable) as caught:
        next(SoundcardSource(SPEAKER, resolver=resolver_for(mic, "system")).frames())
    message = str(caught.value)
    assert "System speaker (Speakers)" in message and "exclusive" in message.lower() and "Privacy" not in message


def test_a_device_that_disappears_for_good_raises_after_releasing_it():
    mic = FakeMic(FakeRecorder(fail_after=2))
    frames = SoundcardSource(MIC, resolver=resolver_for(mic), retry_delay_s=0).frames()
    next(frames), next(frames)
    with pytest.raises(AudioUnavailable, match="stopped"):
        next(frames)
    assert mic.rec.exited


def test_windows_resetting_the_device_mid_recording_is_survived_by_reopening_it():
    recorders = [FakeRecorder(value=0.1, fail_after=2), FakeRecorder(value=0.5)]

    class ResettingMic(FakeMic):
        def recorder(self, samplerate, channels=None, blocksize=None):
            return recorders.pop(0)

    source = SoundcardSource(MIC, resolver=resolver_for(ResettingMic()), retry_delay_s=0)
    frames = source.frames()
    got = [next(frames) for _ in range(4)]
    assert [round(float(f[0]), 2) for f in got] == [0.1, 0.2, 0.5, 1.0]  # carried on with the new recorder
    assert source.reopened == 1
    source.close()
    list(frames)


def test_a_device_that_keeps_failing_is_given_up_on_after_a_few_tries_with_the_reason():
    opened = []

    class DeadMic(FakeMic):
        def recorder(self, samplerate, channels=None, blocksize=None):
            opened.append(1)
            return FakeRecorder(fail_after=0) if len(opened) == 1 else (_ for _ in ()).throw(RuntimeError("Error 0x88890004"))

    frames = SoundcardSource(MIC, resolver=resolver_for(DeadMic()), retry_delay_s=0).frames()
    with pytest.raises(AudioUnavailable) as caught:
        next(frames)
    assert len(opened) == 1 + 3  # the first open plus three reconnect tries
    assert "reset" in str(caught.value) and "reconnect" in str(caught.value)


def test_an_error_while_releasing_a_broken_device_does_not_hide_why_it_broke():
    class BadExit(FakeRecorder):
        def __exit__(self, *exc):
            raise RuntimeError("Error 0x100000001")

    frames = SoundcardSource(MIC, resolver=resolver_for(FakeMic(BadExit(fail_after=1))), retry_delay_s=0).frames()
    next(frames)
    with pytest.raises(AudioUnavailable) as caught:
        next(frames)
    assert "Could not open" not in str(caught.value) and "stopped" in str(caught.value)


def test_an_error_while_releasing_the_device_at_a_normal_stop_is_ignored():
    class BadExit(FakeRecorder):
        def __exit__(self, *exc):
            raise RuntimeError("Error 0x100000001")

    source = SoundcardSource(MIC, resolver=resolver_for(FakeMic(BadExit())))
    frames = source.frames()
    next(frames)
    source.close()
    assert list(frames) == []


def test_windows_error_codes_are_explained_in_words():
    from autt.sources.soundcard_source import explain

    assert "reset" in explain(RuntimeError("Error 0x88890004"))
    assert "exclusive" in explain(RuntimeError("Error 0x8889000a"))
    assert "16 kHz" in explain(RuntimeError("Error 0x88890008"))
    assert explain(RuntimeError("boom")) == "boom"


def test_the_default_device_gets_a_readable_label():
    assert SoundcardSource(resolver=resolver_for(FakeMic())).label == "Default microphone"
    assert SoundcardSource(kind="system", resolver=resolver_for(FakeMic())).label == "Default speaker output"
    assert SoundcardSource(SPEAKER, resolver=resolver_for(FakeMic())).label == "System speaker (Speakers)"


def test_the_fake_source_cuts_audio_into_frames_and_pads_the_last_one():
    audio = np.arange(FRAME * 2 + 100, dtype=np.float32)
    frames = list(FakeSource(audio).frames())
    assert [len(f) for f in frames] == [FRAME] * 3
    assert np.array_equal(np.concatenate(frames)[: len(audio)], audio)
    assert not frames[-1][100:].any()


def test_the_fake_source_can_fail_part_way_like_a_pulled_cable():
    source = FakeSource(np.zeros(FRAME * 10, dtype=np.float32), fail_after_frames=3)
    frames = source.frames()
    for _ in range(3):
        next(frames)
    with pytest.raises(AudioUnavailable, match="unplugged"):
        next(frames)


def test_the_fake_source_stops_when_closed():
    source = FakeSource(np.zeros(FRAME * 100, dtype=np.float32))
    frames = source.frames()
    next(frames)
    source.close()
    assert list(frames) == []
