"""One recording, from Play to Stop: audio goes in, live text comes out.

Two threads, so that slow transcription can never make the recording miss sound:

* the **capture thread** reads 32 ms frames from the audio source, keeps every sample, runs the voice detector and the
  segmenter, and hands transcription jobs to the worker. It never calls the speech engine;
* the **engine thread** is the only one that calls the engine and the only one that emits events, so the events
  always arrive in a sensible order. Jobs that lock text in come before grey "partial" previews; a partial is
  "latest wins" (a newer preview replaces an older one that has not started) and is dropped if its sentence ended.

What the listener sees (``on_event`` is called from the engine thread):

* ``partial``: grey, replaceable text for the sentence being spoken (about once a second);
* ``final``: that sentence is locked in. Every sentence that ends gets exactly one ``final``, empty if the engine
  heard nothing or failed; an empty one just clears the grey text;
* ``error``: something went wrong (a failed transcription, or the audio device stopped);
* ``status``: information (listening, or the time limit was reached);
* ``stopped``: the last event; ``text`` is the whole transcript.

Only sound the voice detector confirmed as speech is sent to the engine (Parakeet invents words from pure noise).
When the audio source fails, everything captured so far is kept and transcribed before ``stopped``.
"""
from __future__ import annotations

import logging
import re
import threading
from collections import deque
from dataclasses import dataclass
from typing import Callable, Literal

import numpy as np

from .recordings import to_int16
from .segmenter import SegEvent, Segmenter
from .sources.base import FRAME, SAMPLE_RATE, AudioSource, AudioUnavailable
from .vad_onnx import StreamVAD, model_path

log = logging.getLogger(__name__)

MIN_SPEECH_S = 0.25  # the segmenter's own minimum: less than this is a click, not a sentence
TENTATIVE_QUIET_S = 0.3  # a sentence is transcribed this far into a pause; the pause rule locks it at 0.6 s


@dataclass(frozen=True)
class Event:
    kind: Literal["status", "partial", "final", "error", "stopped"]
    segment: int = 0
    text: str = ""


def _norm(word: str) -> str:
    return re.sub(r"\W", "", word).casefold()


def merge_overlap(previous: str, new: str, max_words: int = 3) -> str:
    """Drop from the start of ``new`` the words that ``previous`` already ends with.

    Two segments cut at the length limit share 0.3 s of sound, so the engine hears (and writes) those words twice.
    """
    before, after = previous.split(), new.split()
    for count in range(min(max_words, len(before), len(after)), 0, -1):
        head = [_norm(word) for word in after[:count]]
        if all(head) and head == [_norm(word) for word in before[-count:]]:
            return " ".join(after[count:])
    return new


@dataclass(eq=False)
class _Job:
    kind: str  # partial | lock | tentative | commit | notice | clear | stop
    segment: int = 0
    audio: np.ndarray | None = None
    text: str | None = None  # commit: the text to lock; tentative: its result (None if the engine failed)
    overlap: bool = False  # the segment carries on from the previous one with shared sound
    event: Event | None = None  # notice
    key: tuple[int, int] | None = None  # tentative: (segment, samples), to recognise the finished sentence
    promoted: bool = False  # tentative: the pause lasted, so its result is the final
    done: bool = False


def _describe(seconds: float) -> str:
    return f"{seconds / 60:g}-minute" if seconds >= 60 else f"{seconds:g}-second"


class TranscriptionSession:
    def __init__(
        self,
        source: AudioSource,
        engine,
        language: str | None,
        on_event: Callable[[Event], None],
        *,
        partial_interval_s: float = 1.0,
        max_seconds: float = 3600,
        vad=None,
        segmenter: Segmenter | None = None,
    ) -> None:
        if partial_interval_s <= 0 or max_seconds <= 0:
            raise ValueError("partial_interval_s and max_seconds must be above 0.")
        if vad is None:
            model_path()  # fail here, not later on the capture thread, if the voice-detection model is missing
            vad = StreamVAD()
        self._source, self._engine, self._language, self._on_event = source, engine, language, on_event
        self._vad = vad
        self._segmenter = segmenter or Segmenter()
        self._partial_samples = int(partial_interval_s * SAMPLE_RATE)
        self._max_seconds = max_seconds
        self._max_samples = int(max_seconds * SAMPLE_RATE)

        self._pieces: list[np.ndarray] = []  # every captured frame, int16: what "Save audio" writes
        self._samples = 0
        self._cv = threading.Condition()
        self._priority: deque[_Job] = deque()  # guarded by _cv
        self._partial_slot: _Job | None = None  # guarded by _cv; only the newest preview is kept
        self._open_segment: int | None = None  # guarded by _cv for the worker's reads

        # Capture-thread state.
        self._open_start = 0
        self._open_overlap = False
        self._partial_len = 0
        self._last_end: SegEvent | None = None
        self._tentative: _Job | None = None
        self._armed = True

        # Engine-thread state.
        self._tail = ""  # the previous sentence's text, to merge a repeated overlap into the next one
        self._finals: list[str] = []
        self._shown: tuple[int, str] = (0, "")
        self._transcript = ""

        self._capture: threading.Thread | None = None
        self._worker: threading.Thread | None = None

    @property
    def elapsed_s(self) -> float:
        """Seconds of sound captured so far."""
        return self._samples / SAMPLE_RATE

    def recording(self) -> np.ndarray:
        """Every captured sample (int16, 16 kHz, mono), for the save-audio popup."""
        pieces = list(self._pieces)
        return np.concatenate(pieces) if pieces else np.zeros(0, np.int16)

    def start(self) -> None:
        if self._capture is not None:
            raise RuntimeError("This session was already started. Make a new one for the next recording.")
        self._engine.start_session()
        self._emit(Event("status", 0, "listening"))
        self._worker = threading.Thread(target=self._work, name="autt-engine", daemon=True)
        self._capture = threading.Thread(target=self._listen, name="autt-capture", daemon=True)
        self._worker.start()
        self._capture.start()

    def stop(self) -> str:
        """End the recording, wait for the last sentence to be locked in, and return the whole transcript."""
        if self._capture is None:
            return ""
        self._source.close()
        self._capture.join()
        self._worker.join()
        return self._transcript

    # ---- capture thread -------------------------------------------------------------------------------------

    def _listen(self) -> None:
        frames = self._source.frames()
        try:
            for frame in frames:
                self._take(frame)
                if self._samples >= self._max_samples:
                    text = f"The recording reached its {_describe(self._max_seconds)} limit and was stopped."
                    self._post(_Job("notice", event=Event("status", 0, text)))
                    break
        except AudioUnavailable as exc:
            self._post(_Job("notice", event=Event("error", 0, str(exc))))
        except Exception as exc:
            log.exception("The capture thread failed")
            self._post(_Job("notice", event=Event("error", 0, f"The recording stopped unexpectedly: {exc}")))
        finally:
            close = getattr(frames, "close", None)
            if close:
                close()  # lets the source release the device
            self._source.close()
        try:
            for event in self._segmenter.flush():
                self._on_segment(event)
        finally:
            self._post(_Job("stop"))

    def _take(self, frame: np.ndarray) -> None:
        self._pieces.append(to_int16(frame))
        self._samples += FRAME
        prob = float(self._vad.feed(frame)[0])
        for event in self._segmenter.feed(prob, frame):
            self._on_segment(event)
        self._schedule()

    def _on_segment(self, event: SegEvent) -> None:
        if event.kind == "start":
            previous = self._last_end
            self._open_overlap = bool(
                previous
                and previous.reason == "cap"
                and previous.segment_id + 1 == event.segment_id
                and event.start_sample < previous.end_sample
            )
            self._last_end = None
            self._open_start, self._partial_len, self._armed = event.start_sample, 0, True
            with self._cv:
                self._open_segment = event.segment_id
        elif event.kind == "end":
            self._close_open()
            self._last_end = event
            self._lock_in(event)
        else:  # discard: it was a click or a cough
            self._close_open()
            self._last_end = None
            self._post(_Job("clear", segment=event.segment_id))

    def _close_open(self) -> None:
        with self._cv:
            self._open_segment = None
            self._partial_slot = None

    def _lock_in(self, event: SegEvent) -> None:
        key = (event.segment_id, len(event.audio))
        tentative, self._tentative = self._tentative, None
        if tentative is not None and tentative.key == key:
            with self._cv:
                if not tentative.done:
                    tentative.promoted = True  # the engine thread locks it in when its call returns
                    return
                text = tentative.text
            if text is not None:
                self._post(_Job("commit", event.segment_id, text=text, overlap=self._open_overlap))
                return
        self._post(_Job("lock", event.segment_id, audio=event.audio, overlap=self._open_overlap))

    def _schedule(self) -> None:
        """Decide, once per frame, whether the open sentence deserves a preview or an early full transcription."""
        quiet = self._segmenter.quiet_for_s
        if quiet < TENTATIVE_QUIET_S:
            self._armed = True
        if self._open_segment is None or self._segmenter.speech_s < MIN_SPEECH_S:
            return
        segment = self._open_segment
        if quiet >= TENTATIVE_QUIET_S:
            if self._armed:  # once per pause: if the pause lasts, this is exactly the audio that gets locked in
                self._armed = False
                audio = self._segmenter.open_audio()
                self._tentative = _Job("tentative", segment, audio, overlap=self._open_overlap, key=(segment, len(audio)))
                self._post(self._tentative)
        elif (self._samples - self._open_start) - self._partial_len >= self._partial_samples:
            audio = self._segmenter.open_audio()
            self._partial_len = len(audio)
            with self._cv:
                self._partial_slot = _Job("partial", segment, audio, overlap=self._open_overlap)
                self._cv.notify()

    def _post(self, job: _Job) -> None:
        with self._cv:
            self._priority.append(job)
            self._cv.notify()

    # ---- engine thread --------------------------------------------------------------------------------------

    def _work(self) -> None:
        try:
            while True:
                job = self._next_job()
                if job.kind == "stop":
                    break
                try:
                    self._run(job)
                except Exception:
                    log.exception("A transcription job failed unexpectedly")
        finally:
            self._transcript = " ".join(self._finals)
            self._emit(Event("stopped", 0, self._transcript))

    def _next_job(self) -> _Job:
        with self._cv:
            while not self._priority and self._partial_slot is None:
                self._cv.wait()
            if self._priority:
                return self._priority.popleft()
            job, self._partial_slot = self._partial_slot, None
            return job

    def _run(self, job: _Job) -> None:
        if job.kind == "notice":
            self._emit(job.event)
        elif job.kind == "clear":
            if self._shown[0] == job.segment and self._shown[1]:
                self._show(job.segment, "")
        elif job.kind == "commit":
            self._finish(job.segment, job.text, job.overlap)
        elif job.kind == "lock":
            self._lock(job)
        elif job.kind == "tentative":
            self._tentative_call(job)
        elif job.kind == "partial":
            self._preview(job)

    def _transcribe(self, audio: np.ndarray) -> str:
        return (self._engine.transcribe(audio, self._language) or "").strip()

    def _lock(self, job: _Job) -> None:
        try:
            raw = self._transcribe(job.audio)
        except Exception as exc:
            self._fail(job.segment, exc)
        else:
            self._finish(job.segment, raw, job.overlap)

    def _tentative_call(self, job: _Job) -> None:
        problem = None
        try:
            raw = self._transcribe(job.audio)
        except Exception as exc:
            raw, problem = None, exc
        with self._cv:
            job.text, job.done = raw, True
            promoted = job.promoted
        if promoted:
            if problem is None:
                self._finish(job.segment, raw, job.overlap)
            else:
                self._fail(job.segment, problem)

    def _preview(self, job: _Job) -> None:
        if not self._is_open(job.segment):
            return
        try:
            raw = self._transcribe(job.audio)
        except Exception as exc:
            log.debug("A preview failed (the final transcription will report it): %s", exc)
            return
        if self._is_open(job.segment):
            text = merge_overlap(self._tail, raw) if job.overlap else raw
            if text != (self._shown[1] if self._shown[0] == job.segment else ""):
                self._show(job.segment, text)

    def _is_open(self, segment: int) -> bool:
        with self._cv:
            return self._open_segment == segment

    def _show(self, segment: int, text: str) -> None:
        self._shown = (segment, text)
        self._emit(Event("partial", segment, text))

    def _finish(self, segment: int, raw: str, overlap: bool) -> None:
        text = (merge_overlap(self._tail, raw) if overlap else raw).strip()
        self._tail = text or (self._tail if overlap else "")
        if text:
            self._finals.append(text)
        self._shown = (0, "")
        self._emit(Event("final", segment, text))

    def _fail(self, segment: int, exc: Exception) -> None:
        # TranscriptionError and EngineUnavailable messages are written to be shown; anything else is a bug.
        from .engines.base import EngineUnavailable, TranscriptionError

        if isinstance(exc, (TranscriptionError, EngineUnavailable)):
            message = str(exc)
        else:
            log.exception("The engine failed unexpectedly", exc_info=exc)
            message = f"Transcription failed: {exc}"
        self._tail = ""
        self._shown = (0, "")
        self._emit(Event("error", segment, message))
        self._emit(Event("final", segment, ""))

    def _emit(self, event: Event) -> None:
        try:
            self._on_event(event)
        except Exception:
            log.exception("An event handler failed; the recording carries on")
