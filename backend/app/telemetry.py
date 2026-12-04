# In-memory 15-minute rolling telemetry (issue #27). Every process keeps its own buffers:
#   - requests: latency and 5xx/exception outcome of each API request (middleware in main.py)
#   - inference: time spent in predictor.predict on /recognize
#   - scans: whether a /recognize that found products was low-confidence
# Nothing here touches the store or the network, so /health stays as light as before.
#
# The recognition VM is firewalled to the kiosk's network, so the always-on API cannot poll it.
# Instead the VM publishes summary() to the shared store every PUBLISH_S seconds
# (monitoring/recognizer.json); the API reads that snapshot and treats a stale one as unreachable.

import json
import logging
import math
import os
import threading
import time
from collections import deque
from collections.abc import Callable

logger = logging.getLogger(__name__)

WINDOW_S = 15 * 60
PUBLISH_S = 30
SNAPSHOT_KEY = "monitoring/recognizer.json"

clock: Callable[[], float] = time.time  # tests replace this to move time


def low_confidence_threshold() -> float:
    # A product scan whose best box scores below this counts as low-confidence. The kiosk only charges
    # after ~2.0 of summed confidence, so a stream of weak boxes means slow or wrong charges.
    return float(os.environ.get("AVC_LOW_CONFIDENCE", "0.6"))


def percentile(values: list[float], pct: float) -> float | None:
    """Nearest-rank percentile; None for no values."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(pct / 100 * len(ordered)))
    return ordered[rank - 1]


class RollingWindow:
    """(timestamp, value) samples, dropped once older than window_s."""

    def __init__(self, window_s: float = WINDOW_S, maxlen: int = 50_000) -> None:
        self.window_s = window_s
        self._samples: deque[tuple[float, float]] = deque(maxlen=maxlen)
        self._lock = threading.Lock()

    def add(self, value: float, at: float | None = None) -> None:
        with self._lock:
            self._samples.append((clock() if at is None else at, float(value)))

    def values(self) -> list[float]:
        cutoff = clock() - self.window_s
        with self._lock:
            while self._samples and self._samples[0][0] < cutoff:
                self._samples.popleft()
            return [v for _, v in self._samples]

    def clear(self) -> None:
        with self._lock:
            self._samples.clear()


def _rate_pct(flags: list[float]) -> float | None:
    return round(sum(flags) / len(flags) * 100, 1) if flags else None


def _ms(value: float | None) -> int | None:
    return round(value) if value is not None else None


class Telemetry:
    def __init__(self, window_s: float = WINDOW_S) -> None:
        self.request_ms = RollingWindow(window_s)
        self.request_errors = RollingWindow(window_s)  # 1.0 = 5xx or unhandled exception
        self.inference_ms = RollingWindow(window_s)
        self.low_confidence = RollingWindow(window_s)  # 1.0 = low-confidence product scan

    def record_request(self, latency_ms: float, error: bool) -> None:
        now = clock()
        self.request_ms.add(latency_ms, now)
        self.request_errors.add(1.0 if error else 0.0, now)

    def record_inference(self, latency_ms: float) -> None:
        self.inference_ms.add(latency_ms)

    def record_scan(self, top_confidence: float | None) -> None:
        # Empty frames are the kiosk idling on an empty counter, not scans: leave them out.
        if top_confidence is not None:
            self.low_confidence.add(1.0 if top_confidence < low_confidence_threshold() else 0.0)

    def summary(self) -> dict:
        requests = self.request_ms.values()
        inference = self.inference_ms.values()
        scans = self.low_confidence.values()
        return {
            "window_s": int(self.request_ms.window_s),
            "api": {
                "requests": len(requests),
                "latency_p95_ms": _ms(percentile(requests, 95)),
                "error_rate_pct": _rate_pct(self.request_errors.values()),
            },
            "model": {
                "inferences": len(inference),
                "latency_p95_ms": _ms(percentile(inference, 95)),
                "scans": len(scans),
                "low_confidence_rate_pct": _rate_pct(scans),
            },
        }

    def reset(self) -> None:
        for window in (self.request_ms, self.request_errors, self.inference_ms, self.low_confidence):
            window.clear()


telemetry = Telemetry()


# --- Recognizer snapshot publisher (runs on the recognition service only) ---------------------------


def publish_enabled() -> bool:
    return os.environ.get("AVC_PUBLISH_METRICS", "").lower() in ("1", "true", "yes")


def snapshot(model_loaded: bool) -> dict:
    return telemetry.summary() | {"model_loaded": model_loaded, "reported_at": clock()}


class SnapshotPublisher:
    def __init__(self, write: Callable[[bytes], None], model_loaded: Callable[[], bool], interval: float = PUBLISH_S):
        self._write = write
        self._model_loaded = model_loaded
        self.interval = interval
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def publish_once(self) -> None:
        try:
            self._write(json.dumps(snapshot(self._model_loaded())).encode())
        except Exception as exc:  # noqa: BLE001 - a briefly unreachable store must not kill the thread
            logger.warning("Could not publish recognizer metrics: %s", exc)

    def _loop(self) -> None:
        self.publish_once()
        while not self._stop.wait(self.interval):
            self.publish_once()

    def start(self) -> None:
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="metrics-publisher", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5.0)
            self._thread = None
