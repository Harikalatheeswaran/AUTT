"""The live-transcription session: capture thread + one engine worker, tested with a fake source, VAD and engine."""
from __future__ import annotations

import threading
import time

import numpy as np
import pytest
from helpers import SAMPLE_RATE, read_clip

from autt.engines.base import TranscriptionError
from autt.recordings import to_int16
from autt.segmenter import Segmenter
from autt.session import Event, TranscriptionSession, merge_overlap
from autt.sources import FRAME, FakeSource

WORDS = {300: "alpha", 500: "bravo", 700: "charlie"}


def tone(seconds: float, freq: int = 300) -> np.ndarray:
    t = np.arange(int(seconds * SAMPLE_RATE)) / SAMPLE_RATE
    return (0.3 * np.sin(2 * np.pi * freq * t)).astype(np.float32)


def silence(seconds: float) -> np.ndarray:
    return np.zeros(int(seconds * SAMPLE_RATE), np.float32)


class FakeVAD:
    """Speech = loud frame. Keeps the session tests independent of the real model."""

    def reset(self) -> None:
        pass

    def feed(self, frame: np.ndarray) -> np.ndarray:
        return np.array([1.0 if float(np.sqrt(np.mean(frame**2))) > 0.05 else 0.0], np.float32)


def word_of(audio: np.ndarray) -> str:
    """The 'transcript' of a tone: the word for its dominant frequency."""
    peak = np.argmax(np.abs(np.fft.rfft(audio))) * SAMPLE_RATE / len(audio)
    return WORDS[min(WORDS, key=lambda freq: abs(freq - peak))]


class FakeEngine:
    name = "fake"
    supports_language_hint = True

    def __init__(self, *, text_for=word_of, gate: threading.Event | None = None, broken_words=()) -> None:
        self.text_for, self.gate, self.broken_words = text_for, gate, set(broken_words)
        self.calls: list[tuple[float, str | None]] = []
        self.elapsed_at: list[float] = []  # how much sound had been captured when each call began
        self.clock = lambda: 0.0
        self.sessions = 0
        self.entered = threading.Event()

    def load(self, progress=None) -> None:
        pass

    def start_session(self) -> None:
        self.sessions += 1

    def close(self) -> None:
        pass

    def transcribe(self, audio: np.ndarray, language: str | None = None) -> str:
        self.calls.append((len(audio) / SAMPLE_RATE, language))
        self.elapsed_at.append(self.clock())
        self.entered.set()
        if self.gate is not None:
            assert self.gate.wait(10), "the test never opened the gate"
        text = self.text_for(audio)
        if text in self.broken_words:
            raise TranscriptionError("the model hiccuped")
        return text


def wait_for(predicate, timeout: float = 10.0) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(0.005)
    return False


def finished(events: list[Event]) -> bool:
    return any(e.kind == "stopped" for e in list(events))


def make(audio, engine=None, *, pace_s=0.0, language=None, on_event=None, **options):
    events: list[Event] = []

    def collect(event: Event) -> None:
        events.append(event)
        if on_event:
            on_event(event)

    session = TranscriptionSession(FakeSource(audio, pace_s=pace_s), engine or FakeEngine(), language, collect, vad=FakeVAD(), **options)
    return session, events


def record(audio, engine=None, **kwargs):
    """Run a whole recording until the source runs dry; returns (session, events, transcript)."""
    session, events = make(audio, engine, **kwargs)
    session.start()
    assert wait_for(lambda: finished(events)), "the session never reported 'stopped'"
    return session, events, session.stop()


def kinds(events, kind):
    return [e for e in list(events) if e.kind == kind]


def assert_well_formed(events: list[Event]) -> None:
    events = list(events)
    assert events[-1].kind == "stopped" and len(kinds(events, "stopped")) == 1
    finals = [e.segment for e in kinds(events, "final")]
    assert finals == sorted(set(finals)), "finals must arrive once each, in segment order"
    for number in finals:
        mine = [e.kind for e in events if e.segment == number and e.kind in ("partial", "final")]
        assert mine.index("final") == len(mine) - 1, f"segment {number} shows a partial after its final"


TWO_SENTENCES = np.concatenate([silence(0.5), tone(2.5, 300), silence(1.0), tone(2.5, 500), silence(1.0)])


def test_each_sentence_shows_partials_then_one_final_and_the_transcript_joins_them():
    engine = FakeEngine()
    session, events, transcript = record(TWO_SENTENCES, engine, pace_s=0.004)
    assert transcript == "alpha bravo"
    assert [e.text for e in kinds(events, "final")] == ["alpha", "bravo"]
    assert [e.segment for e in kinds(events, "final")] == [1, 2]
    assert any(e.kind == "partial" and e.segment == 1 and e.text == "alpha" for e in events)
    assert kinds(events, "stopped")[0].text == "alpha bravo"
    assert_well_formed(events)


def test_the_engine_hears_the_language_hint_and_a_fresh_session_starts_once():
    engine = FakeEngine()
    record(tone(2.0), engine, language="en")
    assert engine.sessions == 1
    assert engine.calls and all(language == "en" for _, language in engine.calls)


def test_a_session_cannot_be_started_twice():
    session, _events, _ = record(tone(1.0))
    with pytest.raises(RuntimeError, match="already"):
        session.start()


def test_stop_with_no_speech_reports_an_empty_transcript_and_never_calls_the_engine():
    engine = FakeEngine()
    session, events, transcript = record(silence(3.0), engine)
    assert transcript == "" and kinds(events, "stopped")[0].text == ""
    assert engine.calls == [] and kinds(events, "final") == [] and kinds(events, "error") == []
    assert len(session.recording()) >= 3 * SAMPLE_RATE  # the silence is still part of the recording


def test_a_click_is_not_speech_so_it_never_reaches_the_engine():
    engine = FakeEngine()
    _session, events, transcript = record(np.concatenate([silence(0.5), tone(0.1), silence(1.5)]), engine)
    assert transcript == "" and engine.calls == []
    assert kinds(events, "partial") == [] and kinds(events, "final") == []


def test_a_slow_engine_never_blocks_capture_and_partials_coalesce():
    gate = threading.Event()
    engine = FakeEngine(gate=gate)
    session, events = make(tone(8.0), engine, pace_s=0.002)
    session.start()
    assert engine.entered.wait(5), "the first partial should have reached the engine"
    # The engine is stuck, yet the whole 8 s is captured: the capture thread never waits for it.
    assert wait_for(lambda: session.elapsed_s >= 8.0), f"capture stalled at {session.elapsed_s:.1f} s"
    assert len(engine.calls) == 1
    gate.set()
    assert wait_for(lambda: finished(events))
    assert session.stop() == "alpha"
    assert len(engine.calls) <= 2, f"partials should coalesce, but the engine was called {len(engine.calls)} times"
    assert_well_formed(events)


def test_pressing_stop_mid_sentence_still_delivers_that_sentence():
    session, events = make(tone(10.0), pace_s=0.004)
    session.start()
    assert wait_for(lambda: session.elapsed_s > 1.2)
    assert session.stop() == "alpha"
    assert [e.text for e in kinds(events, "final")] == ["alpha"]
    assert session.elapsed_s < 10.0
    assert_well_formed(events)


def test_stop_while_a_partial_is_in_flight_still_finishes_that_segment():
    gate = threading.Event()
    engine = FakeEngine(gate=gate)
    session, events = make(tone(10.0), engine, pace_s=0.002)
    session.start()
    assert engine.entered.wait(5)
    result = []
    stopper = threading.Thread(target=lambda: result.append(session.stop()))
    stopper.start()
    time.sleep(0.2)  # capture has ended and the lock job is waiting behind the stuck partial
    assert stopper.is_alive()
    marker = len(events)
    gate.set()
    stopper.join(10)
    assert result == ["alpha"]
    assert [e.text for e in kinds(events, "final")] == ["alpha"]
    assert [e.kind for e in events[marker:] if e.kind == "partial"] == [], "a preview of a finished sentence was shown"
    assert_well_formed(events)


def test_a_sentence_still_being_transcribed_when_its_pause_is_confirmed_is_locked_in_when_the_call_returns():
    gate = threading.Event()
    engine = FakeEngine(gate=gate)
    session, events = make(np.concatenate([tone(1.5), silence(2.5)]), engine, pace_s=0.004)
    session.start()
    assert engine.entered.wait(5)  # a preview is stuck in the engine
    assert wait_for(lambda: session.elapsed_s >= 3.9)  # ...while the rest of the recording, pause included, is heard
    assert kinds(events, "final") == []
    gate.set()
    assert wait_for(lambda: finished(events))
    assert session.stop() == "alpha"
    seconds = [s for s, _ in engine.calls]
    assert seconds.count(max(seconds)) == 1, "the finished sentence was transcribed twice"


def test_locking_in_a_sentence_always_comes_before_previewing_the_next_one():
    gate = threading.Event()
    engine = FakeEngine(gate=gate)
    audio = np.concatenate([tone(1.5, 300), silence(1.0), tone(5.0, 500)])
    session, events = make(audio, engine, pace_s=0.01)
    session.start()
    assert engine.entered.wait(5)
    assert wait_for(lambda: session.elapsed_s >= 5.0)  # sentence 2 is under way and its preview is waiting
    gate.set()
    assert wait_for(lambda: finished(events))
    session.stop()
    order = [(e.kind, e.segment) for e in events if e.kind in ("partial", "final")]
    assert order.index(("final", 1)) < order.index(("partial", 2))


@pytest.mark.parametrize(
    "audio",
    [
        np.concatenate([tone(1.5), silence(2.0)]),
        np.concatenate([tone(0.8), silence(0.45), tone(0.8), silence(2.0)]),
    ],
    ids=["one pause", "a short pause, then the real one"],
)
def test_the_finished_sentence_is_transcribed_before_the_pause_is_confirmed(audio):
    engine = FakeEngine()
    session, events = make(audio, engine, pace_s=0.015)
    engine.clock = lambda: session.elapsed_s
    session.start()
    assert wait_for(lambda: finished(events))
    session.stop()
    speech_end = (np.nonzero(audio)[0][-1] + 1) / SAMPLE_RATE
    longest = max(range(len(engine.calls)), key=lambda i: engine.calls[i][0])
    # The pause rule confirms the sentence at 0.6 s of quiet; the early transcription starts at 0.3 s.
    assert engine.elapsed_at[longest] < speech_end + 0.5


def test_a_pause_costs_no_second_engine_call_because_the_tentative_result_is_reused():
    engine = FakeEngine()
    _session, events, transcript = record(np.concatenate([silence(0.5), tone(1.5), silence(2.0)]), engine, pace_s=0.004)
    assert transcript == "alpha"
    longest = max(seconds for seconds, _ in engine.calls)
    assert [seconds for seconds, _ in engine.calls].count(longest) == 1, "the finished sentence was transcribed twice"
    assert_well_formed(events)


def test_a_short_pause_inside_a_sentence_does_not_lock_a_half_sentence():
    engine = FakeEngine()
    audio = np.concatenate([silence(0.5), tone(1.0), silence(0.45), tone(1.0), silence(1.0)])
    _session, events, transcript = record(audio, engine, pace_s=0.004)
    assert transcript == "alpha" and len(kinds(events, "final")) == 1
    durations = [seconds for seconds, _ in engine.calls]
    assert max(durations) >= 2.8, "the final should cover both halves of the sentence"
    assert durations.count(max(durations)) == 1, "the second pause should reuse its tentative result too"


def test_partials_are_requested_about_once_a_second_and_a_repeated_text_is_shown_once():
    engine = FakeEngine()
    _session, events, _ = record(tone(5.0), engine, pace_s=0.01)
    assert 4 <= len(engine.calls) <= 7, f"{len(engine.calls)} engine calls for 5 s of speech"
    assert len(kinds(events, "partial")) == 1  # "alpha" every time: the grey text is not re-sent


def test_a_transcription_error_is_reported_and_the_recording_carries_on():
    audio = np.concatenate([silence(0.3), tone(2.0, 300), silence(1.0), tone(2.0, 500), silence(1.0)])
    session, events, transcript = record(audio, FakeEngine(broken_words={"alpha"}), pace_s=0.004)
    assert transcript == "bravo"
    errors = kinds(events, "error")
    assert len(errors) == 1 and errors[0].segment == 1 and "hiccuped" in errors[0].text
    assert [e.segment for e in kinds(events, "final")] == [1, 2], "a failed sentence must still get its (empty) final"
    assert len(session.recording()) >= len(audio) - FRAME  # nothing was lost from the audio
    assert_well_formed(events)


def test_a_source_that_fails_keeps_what_was_heard_and_says_why():
    events: list[Event] = []
    session = TranscriptionSession(FakeSource(tone(3.0), fail_after_frames=60), FakeEngine(), None, events.append, vad=FakeVAD())
    session.start()
    assert wait_for(lambda: finished(events))
    assert session.stop() == "alpha"  # stop() after the failure is harmless
    order = [e.kind for e in events]
    assert order.index("error") < order.index("final") < order.index("stopped")
    assert "stopped delivering sound" in kinds(events, "error")[0].text
    assert len(session.recording()) == 60 * FRAME


def test_the_time_limit_ends_the_recording_by_itself_and_says_so():
    session, events, transcript = record(tone(5.0), max_seconds=2)
    assert transcript == "alpha"
    assert any("limit" in e.text for e in kinds(events, "status"))
    assert 0 <= len(session.recording()) - 2 * SAMPLE_RATE < FRAME
    assert_well_formed(events)


def test_recording_returns_every_captured_sample_as_int16():
    audio = np.concatenate([silence(0.5), tone(1.0), silence(1.0)])
    session, _events, _ = record(audio)
    recording = session.recording()
    assert recording.dtype == np.int16
    expected = to_int16(np.concatenate([audio, np.zeros(-len(audio) % FRAME, np.float32)]))
    assert np.array_equal(recording, expected)


def test_a_broken_event_handler_cannot_kill_the_transcription():
    def explode(event: Event) -> None:
        if event.kind in ("partial", "status"):
            raise RuntimeError("UI bug")

    _session, _events, transcript = record(TWO_SENTENCES, pace_s=0.004, on_event=explode)
    assert transcript == "alpha bravo"


def test_a_hard_cut_repeats_words_that_are_merged_but_a_dip_split_keeps_real_repeats():
    def by_length(audio):
        return "a b c" if len(audio) > 9 * SAMPLE_RATE else "c d e"  # the 2nd part starts with the 1st one's last word

    _s, events, transcript = record(np.concatenate([tone(13.0), silence(1.0)]), FakeEngine(text_for=by_length), pace_s=0.004)
    assert transcript == "a b c d e"  # the 0.3 s overlap is transcribed twice; the repeat is dropped
    second = [e.text for e in kinds(events, "partial") if e.segment == 2]
    assert second and set(second) == {"d e"}, "the grey text of the second part must not repeat the first part's last word"
    assert_well_formed(events)

    def by_length_dip(audio):
        return "go stop" if len(audio) > 7 * SAMPLE_RATE else "stop now"

    audio = np.concatenate([tone(7.0), silence(0.4), tone(3.0), silence(1.0)])
    _s, events, transcript = record(audio, FakeEngine(text_for=by_length_dip))
    assert transcript == "go stop stop now"  # no overlap here, so "stop stop" is genuine speech
    assert len(kinds(events, "final")) == 2


@pytest.mark.parametrize(
    ("previous", "new", "expected"),
    [
        ("please send me the report", "the report today", "today"),
        ("Hello, world.", "world. Again", "Again"),
        ("one two three", "two three four", "four"),
        ("one two", "three four", "three four"),
        ("", "anything", "anything"),
        ("something", "", ""),
        ("and then", "and then", ""),
        ("wait —", "— what", "— what"),
    ],
)
def test_merge_overlap_drops_only_words_that_repeat_the_end_of_the_previous_text(previous, new, expected):
    assert merge_overlap(previous, new) == expected


def test_grey_text_is_cleared_when_what_looked_like_a_sentence_is_discarded():
    # With a stricter segmenter (0.6 s of speech needed) a 0.45 s burst earns a preview but never becomes a sentence.
    engine = FakeEngine()
    audio = np.concatenate([silence(0.5), tone(0.45), silence(1.5)])
    _s, events, transcript = record(audio, engine, pace_s=0.01, partial_interval_s=0.2, segmenter=Segmenter(min_speech_s=0.6))
    shown = [e for e in events if e.kind == "partial" and e.segment == 1]
    assert shown and shown[0].text == "alpha", "the burst should have been previewed first"
    assert shown[-1].text == "" and kinds(events, "final") == [] and transcript == ""


def test_the_real_voice_detector_cuts_a_real_clip_into_one_sentence():
    clip = np.concatenate([read_clip("short_2s.wav"), silence(1.2)])
    events: list[Event] = []
    engine = FakeEngine(text_for=lambda audio: "heard")
    session = TranscriptionSession(FakeSource(clip), engine, None, events.append)  # default VAD: the Silero model
    session.start()
    assert wait_for(lambda: finished(events), 20)
    assert session.stop() == "heard"
    assert [e.text for e in kinds(events, "final")] == ["heard"]
    assert_well_formed(events)


@pytest.mark.slow
def test_a_real_clip_through_the_real_engine_is_transcribed_in_full():
    from autt import models, offline
    from autt.engines import registry

    if not models.is_downloaded(models.get_spec("parakeet-v3-int8")):
        pytest.skip("parakeet-v3-int8 is not downloaded")
    offline.enforce()
    engine = registry.get_engine("parakeet", model_id="parakeet-v3-int8")
    engine.load()
    clip = np.concatenate([silence(0.5), read_clip("medium_5s.wav"), silence(1.2)])
    events: list[Event] = []
    session = TranscriptionSession(FakeSource(clip, pace_s=0.032), engine, None, events.append)
    session.start()
    assert wait_for(lambda: finished(events), 60)
    text = session.stop().lower().replace(",", "").replace(".", "")
    assert text == "hello team i am testing the new transcription app and checking how quickly the text appears"
    assert any(e.kind == "partial" and e.text for e in events), "live partial text should appear while the clip plays"
    assert_well_formed(events)
