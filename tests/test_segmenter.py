from __future__ import annotations

import numpy as np
import pytest

from autt.segmenter import Segmenter

FRAME = 512
FRAME_S = FRAME / 16000  # 0.032 s
SPEECH, QUIET = 0.9, 0.05


def frame(index: int) -> np.ndarray:
    return np.full(FRAME, index, dtype=np.float32)  # every sample says which frame it came from


def run(pattern, segmenter=None, first=0):
    """Feed [(probability, frame_count), ...]; returns (segmenter, events with the index each arrived at)."""
    segmenter = segmenter or Segmenter()
    arrived, index = [], first
    for prob, count in pattern:
        for _ in range(count):
            for event in segmenter.feed(prob, frame(index)):
                arrived.append((index, event))
            index += 1
    return segmenter, arrived


def indices(event) -> list[int]:
    return event.audio.reshape(-1, FRAME)[:, 0].astype(int).tolist()


def kinds(arrived):
    return [event.kind for _, event in arrived]


def test_a_pause_of_0_6_seconds_ends_the_segment_and_not_before():
    _, early = run([(QUIET, 20), (SPEECH, 30), (QUIET, 18)])  # 18 x 0.032 s = 0.576 s of quiet
    assert kinds(early) == ["start"]
    _, arrived = run([(QUIET, 20), (SPEECH, 30), (QUIET, 19)])  # 0.608 s
    assert kinds(arrived) == ["start", "end"]
    index, end = arrived[1]
    assert index == 20 + 30 + 19 - 1 and end.reason == "pause"


def test_the_segment_starts_before_the_first_word_so_the_word_is_not_clipped():
    _, arrived = run([(QUIET, 20), (SPEECH, 30), (QUIET, 25)])
    end = arrived[1][1]
    pre = 20 - indices(end)[0]
    assert pre * FRAME_S >= 0.4  # spike S4: 0.2 s of pre-roll lost the word "Please"
    assert end.start_sample == indices(end)[0] * FRAME


def test_only_a_short_tail_of_the_silence_is_kept():
    _, arrived = run([(QUIET, 20), (SPEECH, 30), (QUIET, 25)])
    frames = indices(arrived[1][1])
    tail = [i for i in frames if i >= 50]
    assert frames[-1] == 50 + len(tail) - 1 and 0.3 <= len(tail) * FRAME_S < 0.35
    assert arrived[1][1].end_sample == (frames[-1] + 1) * FRAME


def test_a_click_shorter_than_a_syllable_is_discarded_not_transcribed():
    _, arrived = run([(QUIET, 20), (SPEECH, 3), (QUIET, 25)])
    assert kinds(arrived) == ["start", "discard"]
    assert arrived[1][1].audio is None and arrived[1][1].segment_id == arrived[0][1].segment_id


def test_a_word_of_a_third_of_a_second_is_kept():
    _, arrived = run([(QUIET, 20), (SPEECH, 10), (QUIET, 25)])
    assert kinds(arrived) == ["start", "end"]


def test_in_between_probabilities_do_not_count_as_a_pause():
    # 0.35..0.5 is the hysteresis band: not loud enough to start, not quiet enough to stop
    _, arrived = run([(QUIET, 20), (SPEECH, 10), (0.4, 60), (SPEECH, 10), (QUIET, 25)])
    assert kinds(arrived) == ["start", "end"]


def test_continuous_speech_is_cut_at_ten_seconds_with_overlap_and_no_sample_lost():
    seg, arrived = run([(QUIET, 20), (SPEECH, 1250), (QUIET, 25)])  # 40 s of unbroken speech
    ends = [event for _, event in arrived if event.kind == "end"]
    assert [e.reason for e in ends[:-1]] == ["cap"] * (len(ends) - 1) and ends[-1].reason == "pause"
    assert all(len(e.audio) <= 10.0 * 16000 for e in ends)
    assert len(ends[0].audio) >= 9.9 * 16000  # cut at the limit, not earlier
    overlap_frames = len(set(indices(ends[0])) & set(indices(ends[1])))
    assert 0.3 <= overlap_frames * FRAME_S < 0.36
    covered = set().union(*(set(indices(e)) for e in ends))
    assert set(range(20, 1270)) <= covered  # every speech frame is in some segment
    ids = [e.segment_id for e in ends]
    assert ids == sorted(set(ids))


def test_a_natural_dip_late_in_a_long_run_is_used_instead_of_cutting_a_word_in_half():
    _, arrived = run([(QUIET, 20), (SPEECH, 219), (QUIET, 8), (SPEECH, 100), (QUIET, 25)])  # 7 s, 0.26 s dip, 3 s
    ends = [(i, e) for i, e in arrived if e.kind == "end"]
    assert len(ends) == 2
    first_index, first = ends[0]
    assert first.reason == "cap" and first_index <= 20 + 219 + 8
    second = ends[1][1]
    assert not set(indices(first)) & set(range(20, 20 + 219)) & set(indices(second))  # no duplicated speech
    assert set(range(20 + 219, 20 + 219 + 8)) & set(indices(second))  # the dip is still given to the next segment


def test_a_dip_early_in_a_segment_does_not_split_it():
    _, arrived = run([(QUIET, 20), (SPEECH, 60), (QUIET, 8), (SPEECH, 60), (QUIET, 25)])
    assert kinds(arrived) == ["start", "end"]


def test_flush_ends_the_segment_that_is_still_open_when_the_user_presses_stop():
    seg, arrived = run([(QUIET, 20), (SPEECH, 40)])
    assert kinds(arrived) == ["start"]
    events = seg.flush()
    assert [e.kind for e in events] == ["end"] and events[0].reason == "flush"
    assert indices(events[0])[-1] == 59
    assert seg.flush() == []


def test_flush_discards_a_blip_and_does_nothing_when_idle():
    seg, _ = run([(QUIET, 20), (SPEECH, 2)])
    assert [e.kind for e in seg.flush()] == ["discard"]
    assert Segmenter().flush() == []


def test_open_audio_shows_the_growing_segment_for_the_grey_partial_text():
    seg, _ = run([(QUIET, 20)])
    assert seg.open_audio() is None
    seg, _ = run([(SPEECH, 10)], seg, first=20)
    first = seg.open_audio()
    seg, _ = run([(SPEECH, 10)], seg, first=30)
    assert len(seg.open_audio()) == len(first) + 10 * FRAME
    first[:] = -1  # a copy: changing it must not corrupt the segment
    assert seg.open_audio().min() >= 0


def test_quiet_for_reports_how_long_it_has_been_quiet():
    seg, _ = run([(SPEECH, 40), (QUIET, 10)])
    assert seg.quiet_for_s == pytest.approx(10 * FRAME_S)
    seg, _ = run([(SPEECH, 1)], seg, first=50)
    assert seg.quiet_for_s == 0


def test_speech_s_counts_only_speech_so_a_blip_can_be_told_from_a_sentence():
    seg, _ = run([(QUIET, 20), (SPEECH, 10), (0.2, 5)])
    assert seg.speech_s == pytest.approx(10 * FRAME_S)  # the pre-roll and the quiet frames do not count
    seg.flush()
    assert seg.speech_s == 0.0


def test_after_a_long_pause_the_next_segment_still_gets_its_pre_roll():
    _, arrived = run([(QUIET, 20), (SPEECH, 30), (QUIET, 19), (QUIET, 2), (SPEECH, 30), (QUIET, 25)])
    second = [e for _, e in arrived if e.kind == "end"][1]
    assert 71 - indices(second)[0] >= 12  # it begins at least 0.4 s before the first loud frame (index 71)


def test_random_conversations_never_lose_speech_or_leave_a_segment_open():
    rng = np.random.default_rng(7)
    for _ in range(25):
        pattern, speech_frames, cursor = [(QUIET, 30)], set(), 30
        for _ in range(int(rng.integers(2, 6))):
            run_len = int(rng.integers(16, 480))  # 0.5 s .. 15 s of speech
            pause = int(rng.integers(26, 70))  # 0.8 s .. 2.2 s of quiet
            pattern += [(SPEECH, run_len), (QUIET, pause)]
            speech_frames |= set(range(cursor, cursor + run_len))
            cursor += run_len + pause
        seg, arrived = run(pattern)
        arrived += [(None, e) for e in seg.flush()]
        ends = [e for _, e in arrived if e.kind == "end"]
        assert all(len(e.audio) <= 10.0 * 16000 for e in ends)
        assert speech_frames <= set().union(*(set(indices(e)) for e in ends))
        started = [e.segment_id for _, e in arrived if e.kind == "start"]
        finished = [e.segment_id for _, e in arrived if e.kind in ("end", "discard")]
        assert started == finished and seg.open_audio() is None


def test_real_speech_through_the_real_vad_gives_one_segment_per_spoken_clip():
    from autt.vad_onnx import StreamVAD
    from helpers import read_clip

    rng = np.random.default_rng(1)
    hush = lambda s: (rng.standard_normal(int(s * 16000)) * 0.003).astype(np.float32)  # noqa: E731
    short, medium = read_clip("short_2s.wav"), read_clip("medium_5s.wav")
    audio = np.concatenate([hush(1.0), short, hush(1.5), medium, hush(1.0)])

    vad, seg, ends = StreamVAD(), Segmenter(), []
    probs = vad.feed(audio)
    for i, prob in enumerate(probs):
        ends += [e for e in seg.feed(prob, audio[i * FRAME : (i + 1) * FRAME]) if e.kind == "end"]
    ends += seg.flush()

    # The 6.2 s clip is past the 6 s soft cap, so the dip at the end of its sentence closes it ~0.4 s sooner than
    # the 0.6 s pause would. The empty segment that opens after that is discarded, never transcribed.
    assert [e.reason for e in ends] == ["pause", "cap"]
    audible = lambda clip, at: (at + np.flatnonzero(np.abs(clip) > 0.01)[[0, -1]]).tolist()  # noqa: E731  (the clips have silent padding)
    short_from, short_to = audible(short, 16000)
    medium_from, medium_to = audible(medium, int((1.0 + len(short) / 16000 + 1.5) * 16000))
    assert ends[0].start_sample <= short_from and ends[0].end_sample >= short_to
    assert ends[1].start_sample <= medium_from and ends[1].end_sample >= medium_to
    assert ends[0].end_sample <= ends[1].start_sample  # the two sentences are not mixed together


def test_nonsense_settings_are_refused():
    with pytest.raises(ValueError):
        Segmenter(start_prob=0.3, end_prob=0.5)
    with pytest.raises(ValueError):
        Segmenter(soft_cap_s=12.0, max_segment_s=10.0)
    with pytest.raises(ValueError, match="512"):
        Segmenter().feed(0.5, np.zeros(100, dtype=np.float32))
