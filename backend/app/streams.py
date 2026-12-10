# Kiosk frame streams: the swipe vote runs here, per kiosk, so the kiosk can send frames on a fixed
# 15 fps timer with several in flight. Each frame carries the kiosk's stream id and capture time (ms).
# Frames are voted in capture order; one whose stream already has a newer frame waiting or done is
# skipped before inference, so a slow box drops frames instead of falling behind.

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from swipe import Swipe

from .telemetry import low_confidence_threshold

IDLE_S = 60.0  # forget a stream after this long without frames
MAX_STREAMS = 256


@dataclass
class Stream:
    swipe: Swipe = field(default_factory=Swipe)
    newest_t: float = float("-inf")  # newest capture time received
    voted_t: float = float("-inf")  # newest capture time voted
    flagged: bool = False  # this swipe already asked the kiosk for a review frame
    charges: int = 0
    charged_item: Any = None
    seen: float = 0.0


@dataclass(frozen=True)
class Verdict:
    # The current swipe's charged item and the stream's charge count, repeated on every reply until the
    # item leaves the frame: the kiosk adds it once per new count, so one lost reply doesn't lose a charge.
    add: Any = None
    charge: int = 0
    review: str | None = None  # "ambiguous" or "low_confidence": the kiosk may send this frame for review


_lock = threading.Lock()
_run_lock = threading.Lock()  # one inference at a time, so "newer frame waiting" is decided in arrival order
_streams: dict[str, Stream] = {}


def arrive(stream_id: str, t: float) -> None:
    now = time.monotonic()
    with _lock:
        for key in [k for k, s in _streams.items() if now - s.seen > IDLE_S]:
            del _streams[key]
        stream = _streams.get(stream_id)
        if stream is None:
            if len(_streams) >= MAX_STREAMS:
                del _streams[min(_streams, key=lambda k: _streams[k].seen)]
            stream = _streams[stream_id] = Stream()
        stream.seen = now
        stream.newest_t = max(stream.newest_t, t)


def run_latest[T](stream_id: str, t: float, predict: Callable[[], T]) -> T | None:
    """Run predict() unless a newer frame of this stream has arrived; None when skipped."""
    with _run_lock:
        with _lock:
            stream = _streams.get(stream_id)
            if stream is not None and stream.newest_t > t:
                return None
        return predict()


def vote(stream_id: str, t: float, top: tuple[str, float] | None, item: Any = None) -> Verdict:
    """Vote one frame's top (sku, confidence); item is what to charge if this frame charges it."""
    with _lock:
        stream = _streams.get(stream_id)
        if stream is None:
            return Verdict()
        swipe = stream.swipe
        review = None
        if t > stream.voted_t:  # frames vote in capture order; a late one only reports
            stream.voted_t = t
            if not swipe.charged and not swipe.votes:
                stream.flagged = False  # a new swipe
            counted = top is not None and not swipe.charged
            products = len(set(swipe.votes) | {top[0]}) if counted else 0
            if swipe.push(t, top):
                stream.charges += 1
                stream.charged_item = item
            if counted and not stream.flagged:
                if products >= 2:
                    review = "ambiguous"
                elif top[1] < low_confidence_threshold():
                    review = "low_confidence"
                stream.flagged = review is not None
        return Verdict(
            add=stream.charged_item if swipe.charged else None,
            charge=stream.charges,
            review=review,
        )


def reset() -> None:
    with _lock:
        _streams.clear()
