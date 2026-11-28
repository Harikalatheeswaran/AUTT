"""Turns a stream of per-frame speech probabilities into speech segments (one segment is roughly one sentence).

Feed it one probability and the 512 audio samples it was computed from, per call. It answers with events:

* ``start``   - speech began; the segment is now open (use ``open_audio()`` for grey partial text). A segment that
                carries on after a split can open with no speech in it yet (``speech_s == 0``): show nothing for it.
* ``end``     - the segment is finished; ``audio`` is what to transcribe and lock in.
* ``discard`` - what looked like speech was only a click or cough; nothing to transcribe.

A segment ends on a pause (``reason="pause"``), at Stop (``"flush"``), or because it got too long (``"cap"``).
Too-long segments are split at a natural dip in the speech, or hard at the limit with a short overlap so no
word is lost. The speech engine is slower on long audio, which is why segments are capped.
"""
from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass

import numpy as np

from .engines.base import prepare_audio
from .vad_onnx import FRAME, SAMPLE_RATE

FRAME_S = FRAME / SAMPLE_RATE


@dataclass(frozen=True)
class SegEvent:
    kind: str  # "start" | "end" | "discard"
    segment_id: int
    reason: str | None = None  # "pause" | "flush" | "cap" on end/discard
    audio: np.ndarray | None = None  # float32, on "end" only
    start_sample: int = 0  # position on the whole recording's timeline
    end_sample: int = 0


def _frames_for(seconds: float) -> int:
    return max(1, math.ceil(seconds / FRAME_S - 1e-9))


class Segmenter:
    def __init__(
        self,
        *,
        start_prob: float = 0.5,
        end_prob: float = 0.35,
        end_silence_s: float = 0.6,
        preroll_s: float = 0.4,
        tail_s: float = 0.3,
        min_speech_s: float = 0.25,
        max_segment_s: float = 10.0,
        overlap_s: float = 0.3,
        soft_cap_s: float = 6.0,
        soft_dip_s: float = 0.2,
    ) -> None:
        if not 0 < end_prob <= start_prob < 1:
            raise ValueError("Need 0 < end_prob <= start_prob < 1: speech starts above start_prob and stops below end_prob.")
        if not 0 < soft_cap_s < max_segment_s:
            raise ValueError("soft_cap_s must be above 0 and below max_segment_s.")
        self._start_prob, self._end_prob = start_prob, end_prob
        self._end_frames = _frames_for(end_silence_s)
        self._preroll_frames = _frames_for(preroll_s)  # 0.2 s clipped the first word in testing; 0.4 s does not
        self._tail_frames = _frames_for(tail_s)
        self._min_speech_frames = _frames_for(min_speech_s)
        self._max_frames = int(max_segment_s / FRAME_S)  # rounded down: a segment never exceeds the limit
        self._overlap_frames = _frames_for(overlap_s)
        self._soft_frames = _frames_for(soft_cap_s)
        self._dip_frames = _frames_for(soft_dip_s)
        if self._overlap_frames >= self._max_frames:
            raise ValueError("overlap_s must be much shorter than max_segment_s.")
        self.reset()

    def reset(self) -> None:
        self._count = 0  # frames fed so far; frame i covers samples [i * FRAME, (i + 1) * FRAME)
        self._quiet = 0  # consecutive frames below end_prob
        self._ring: deque[np.ndarray] = deque(maxlen=self._preroll_frames)
        self._frames: list[np.ndarray] | None = None  # the open segment; None when idle
        self._voiced: list[bool] = []
        self._start_frame = 0
        self._id = 0
        self._continuation = False

    @property
    def quiet_for_s(self) -> float:
        return self._quiet * FRAME_S

    @property
    def speech_s(self) -> float:
        """Seconds of speech in the open segment (0 when none is open)."""
        return sum(self._voiced) * FRAME_S if self._frames is not None else 0.0

    def open_audio(self) -> np.ndarray | None:
        """A copy of the audio of the segment that is still open, or None."""
        return None if self._frames is None else np.concatenate(self._frames)

    def feed(self, prob: float, frame: np.ndarray) -> list[SegEvent]:
        samples = prepare_audio(frame)
        if samples.size != FRAME:
            raise ValueError(f"The segmenter takes frames of exactly {FRAME} samples, got {samples.size}.")
        samples = samples.copy()
        index = self._count
        self._count += 1
        voiced = prob >= self._end_prob
        self._quiet = 0 if voiced else self._quiet + 1

        events: list[SegEvent] = []
        if self._frames is None:
            if prob >= self._start_prob:
                lead = list(self._ring)
                self._open(index - len(lead), lead + [samples], [False] * len(lead) + [True], continuation=False)
                events.append(self._event("start"))
        else:
            self._frames.append(samples)
            self._voiced.append(voiced)
            events += self._check_limits()
        self._ring.append(samples)
        return events

    def flush(self) -> list[SegEvent]:
        """Stop pressed: finish the open segment, if any."""
        if self._frames is None:
            return []
        events = [self._close("flush", self._trimmed_length())]
        self._frames = None
        return events

    def _check_limits(self) -> list[SegEvent]:
        length = len(self._frames)
        if self._quiet >= self._end_frames:
            events = [self._close("pause", self._trimmed_length())]
            self._frames = None
            return events
        if length >= self._max_frames:
            seed = self._frames[-self._overlap_frames :]
            return self._split("cap", length, seed_from=length - len(seed))
        last = self._last_voiced()
        trailing = length - 1 - last
        if length >= self._soft_frames and last >= 0 and trailing >= self._dip_frames:
            cut = last + 1 + trailing // 2  # split the quiet dip in half: no speech is repeated or cut
            return self._split("cap", cut, seed_from=cut)
        return []

    def _split(self, reason: str, cut: int, seed_from: int) -> list[SegEvent]:
        """Close the open segment at ``cut`` and open the next one, which carries on from ``seed_from``."""
        events = [self._close(reason, cut)]
        frames, voiced = self._frames, self._voiced
        self._open(self._start_frame + seed_from, frames[seed_from:], [False] * len(voiced[seed_from:]), continuation=True)
        events.append(self._event("start"))
        return events

    def _open(self, start_frame: int, frames: list[np.ndarray], voiced: list[bool], continuation: bool) -> None:
        self._id += 1
        self._start_frame, self._frames, self._voiced, self._continuation = start_frame, frames, voiced, continuation

    def _last_voiced(self) -> int:
        for position in range(len(self._voiced) - 1, -1, -1):
            if self._voiced[position]:
                return position
        return -1

    def _trimmed_length(self) -> int:
        """Frames to keep when the speech has stopped: up to the last speech plus a short tail of silence."""
        last = self._last_voiced()
        return len(self._frames) if last < 0 else min(len(self._frames), last + 1 + self._tail_frames)

    def _event(self, kind: str) -> SegEvent:
        return SegEvent(kind, self._id, start_sample=self._start_frame * FRAME, end_sample=self._start_frame * FRAME)

    def _close(self, reason: str, cut: int) -> SegEvent:
        speech_frames = sum(self._voiced[:cut])
        # A segment that continues a split one is kept for any new speech: the overlap gives it context, and
        # dropping a few frames would lose the last syllable. Fresh segments must clear the minimum.
        needed = 1 if self._continuation else self._min_speech_frames
        start, end = self._start_frame * FRAME, (self._start_frame + cut) * FRAME
        if speech_frames < needed:
            return SegEvent("discard", self._id, reason, None, start, end)
        return SegEvent("end", self._id, reason, np.concatenate(self._frames[:cut]), start, end)
