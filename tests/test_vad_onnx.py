from __future__ import annotations

import numpy as np
import pytest

from autt.vad_onnx import FRAME, SAMPLE_RATE, StreamVAD
from helpers import read_clip

FRAME_S = FRAME / SAMPLE_RATE


def silence(seconds: float) -> np.ndarray:
    rng = np.random.default_rng(0)
    return (rng.standard_normal(int(seconds * SAMPLE_RATE)) * 0.003).astype(np.float32)


def speech_runs(probs: np.ndarray, merge_gap_s: float = 0.5) -> list[tuple[float, float]]:
    """(start, end) seconds of runs where the model says speech, merging gaps shorter than merge_gap_s."""
    runs: list[list[int]] = []
    for index in np.flatnonzero(probs >= 0.5):
        if runs and (index - runs[-1][1]) * FRAME_S <= merge_gap_s:
            runs[-1][1] = int(index)
        else:
            runs.append([int(index), int(index)])
    return [(a * FRAME_S, (b + 1) * FRAME_S) for a, b in runs]


def test_background_noise_is_not_speech():
    probs = StreamVAD().feed(silence(3))
    assert len(probs) == 3 * SAMPLE_RATE // FRAME and probs.max() < 0.2


def test_each_spoken_clip_is_found_where_it_is_and_the_gaps_stay_empty():
    short, medium = read_clip("short_2s.wav"), read_clip("medium_5s.wav")
    gap = silence(2.0)
    audio = np.concatenate([silence(1.0), short, gap, medium, silence(1.0)])
    runs = speech_runs(StreamVAD().feed(audio))

    short_at = 1.0
    medium_at = 1.0 + len(short) / SAMPLE_RATE + 2.0
    assert len(runs) == 2
    (a1, b1), (a2, b2) = runs
    assert short_at - 0.1 <= a1 and b1 <= short_at + len(short) / SAMPLE_RATE + 0.1
    assert medium_at - 0.1 <= a2 and b2 <= medium_at + len(medium) / SAMPLE_RATE + 0.1


def test_the_result_does_not_depend_on_how_the_audio_is_chunked():
    audio = np.concatenate([silence(0.5), read_clip("short_2s.wav"), silence(0.5)])
    whole = StreamVAD().feed(audio)
    for size in (100, 512, 1500, 4097):
        vad = StreamVAD()
        pieces = [vad.feed(audio[i : i + size]) for i in range(0, len(audio), size)]
        assert np.allclose(np.concatenate(pieces), whole, atol=1e-5), size


def test_samples_that_do_not_fill_a_frame_are_kept_for_the_next_call():
    vad = StreamVAD()
    assert len(vad.feed(silence(700 / SAMPLE_RATE))) == 1
    assert len(vad.feed(silence(324 / SAMPLE_RATE))) == 1  # 700 + 324 = 2 frames in total


def test_reset_forgets_what_was_heard_before():
    audio = np.concatenate([silence(0.3), read_clip("short_2s.wav")])
    vad = StreamVAD()
    first = vad.feed(audio)
    vad.reset()
    assert np.allclose(vad.feed(audio), first)


def test_integer_samples_are_refused_instead_of_silently_mis_scaled():
    with pytest.raises(TypeError, match="float"):
        StreamVAD().feed(np.zeros(FRAME, dtype=np.int16))
