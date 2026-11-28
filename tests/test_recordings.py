from __future__ import annotations

import datetime
import wave

import numpy as np
import pytest

from autt import recordings


def read_back(path):
    with wave.open(str(path), "rb") as clip:
        return clip.getframerate(), clip.getnchannels(), clip.getsampwidth(), np.frombuffer(clip.readframes(clip.getnframes()), np.int16)


NOW = datetime.datetime(2026, 11, 28, 14, 25, 1)


def test_the_saved_file_is_a_16_khz_mono_16_bit_wav_with_the_same_samples(tmp_path):
    samples = (np.sin(np.linspace(0, 200, 16000)) * 20000).astype(np.int16)
    path = recordings.save_wav(samples, tmp_path, NOW)
    assert path == tmp_path / "AUTT_Audio_20261128-142501.wav"
    rate, channels, width, data = read_back(path)
    assert (rate, channels, width) == (16000, 1, 2)
    assert np.array_equal(data, samples)


def test_the_audio_folder_is_created_when_it_does_not_exist_yet(tmp_path):
    path = recordings.save_wav(np.ones(160, dtype=np.int16), tmp_path / "deep" / "Audio", NOW)
    assert path.is_file()


def test_the_folder_defaults_to_the_audio_folder_from_paths(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTT_AUDIO_DIR", str(tmp_path / "mine"))
    assert recordings.save_wav(np.ones(160, dtype=np.int16), when=NOW).parent == tmp_path / "mine"


def test_an_existing_recording_is_never_overwritten(tmp_path):
    first = recordings.save_wav(np.full(160, 1, dtype=np.int16), tmp_path, NOW)
    second = recordings.save_wav(np.full(160, 2, dtype=np.int16), tmp_path, NOW)
    third = recordings.save_wav(np.full(160, 3, dtype=np.int16), tmp_path, NOW)
    assert [p.name for p in (first, second, third)] == [
        "AUTT_Audio_20261128-142501.wav",
        "AUTT_Audio_20261128-142501_2.wav",
        "AUTT_Audio_20261128-142501_3.wav",
    ]
    assert [read_back(p)[3][0] for p in (first, second, third)] == [1, 2, 3]


def test_no_temporary_file_is_left_behind(tmp_path):
    recordings.save_wav(np.ones(160, dtype=np.int16), tmp_path, NOW)
    assert [p.name for p in tmp_path.iterdir()] == ["AUTT_Audio_20261128-142501.wav"]


def test_a_failed_write_leaves_neither_a_half_file_nor_a_temp_file(tmp_path, monkeypatch):
    def broken(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(recordings.wave, "open", broken)
    with pytest.raises(OSError, match="disk full"):
        recordings.save_wav(np.ones(160, dtype=np.int16), tmp_path, NOW)
    assert list(tmp_path.iterdir()) == []


def test_samples_that_are_not_int16_are_refused_instead_of_saved_with_the_wrong_volume(tmp_path):
    with pytest.raises(TypeError, match="int16"):
        recordings.save_wav(np.zeros(160, dtype=np.float32), tmp_path, NOW)
    assert list(tmp_path.iterdir()) == []


def test_there_is_nothing_to_save_when_nothing_was_recorded(tmp_path):
    with pytest.raises(ValueError, match="no audio"):
        recordings.save_wav(np.zeros(0, dtype=np.int16), tmp_path, NOW)


def test_float_audio_can_be_converted_for_saving():
    out = recordings.to_int16(np.array([0.0, 0.5, -0.5, 1.0, -1.0, 2.0, -2.0], dtype=np.float32))
    assert out.dtype == np.int16
    assert out.tolist() == [0, 16384, -16384, 32767, -32767, 32767, -32767]
