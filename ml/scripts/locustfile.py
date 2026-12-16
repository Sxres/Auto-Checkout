"""Short load test (plan-load-test.md). One KioskUser = one kiosk at the old ~5 fps; one StreamKioskUser = one
kiosk as it runs since #36: 15 fps, stream id + capture time, up to 3 requests in flight.

uvx locust -f ml/scripts/locustfile.py,ml/scripts/kiosk_shape.py StreamKioskUser --headless --host http://<vm>:8000
uvx locust -f ml/scripts/locustfile.py ManagerUser --headless -u 50 -r 5 -t 3m --host <api_url>
LOAD_FRAMES points at a folder of 640-px JPEGs (q85, like Kiosk.svelte captureFrame()).
"""

import itertools
import os
import time
import uuid
from pathlib import Path

import gevent
from locust import HttpUser, between, constant_pacing, task

FRAMES = [p.read_bytes() for p in sorted(Path(os.environ.get("LOAD_FRAMES", "frames")).glob("*.jpg"))]
assert FRAMES, "LOAD_FRAMES has no .jpg files"


class KioskUser(HttpUser):
    wait_time = constant_pacing(0.2)

    def on_start(self):
        self.frames = itertools.cycle(FRAMES)

    @task
    def recognize(self):
        self.client.post("/recognize", files={"file": ("frame.jpg", next(self.frames), "image/jpeg")}, timeout=5)


class StreamKioskUser(HttpUser):
    """Kiosk.svelte FRAME_MS = 67 and state.svelte.js MAX_IN_FLIGHT = 3: frames go out on a timer, not after a reply."""

    wait_time = constant_pacing(1 / 15)

    def on_start(self):
        self.frames = itertools.cycle(FRAMES)
        self.stream = uuid.uuid4().hex
        self.start = time.monotonic()
        self.in_flight = 0

    @task
    def frame(self):
        if self.in_flight >= 3:  # the kiosk drops the frame
            self.environment.events.request.fire(
                request_type="KIOSK", name="dropped (3 in flight)", response_time=0, response_length=0, exception=None
            )
            return
        self.in_flight += 1
        gevent.spawn(self._send, next(self.frames), (time.monotonic() - self.start) * 1000)

    def _send(self, frame, t):
        try:
            files = {"file": ("frame.jpg", frame, "image/jpeg")}
            data = {"stream": self.stream, "t": f"{t:.1f}"}
            with self.client.post("/recognize", files=files, data=data, timeout=1.5, catch_response=True) as r:
                if r.ok and r.json().get("skipped"):
                    r.request_meta["name"] = "/recognize (skipped: newer frame waiting)"
        finally:
            self.in_flight -= 1


class ManagerUser(HttpUser):
    wait_time = between(1, 3)

    @task(3)
    def overview(self):
        self.client.get("/overview")

    @task(2)
    def products(self):
        self.client.get("/products")

    @task(2)
    def review(self):
        self.client.get("/review")

    @task
    def metrics(self):
        self.client.get("/metrics/summary")

    @task
    def health(self):
        self.client.get("/health")
