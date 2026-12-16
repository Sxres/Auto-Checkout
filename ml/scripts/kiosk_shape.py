"""Kiosk step-up for the load test: 1 → 2 → 4 → 6 → 8 kiosks, 2 min each. Own file so the API run has no shape."""

from locust import LoadTestShape

STEP_S = 120
KIOSKS = [1, 2, 4, 6, 8]


class KioskSteps(LoadTestShape):
    def tick(self):
        step = int(self.get_run_time() // STEP_S)
        return (KIOSKS[step], KIOSKS[step]) if step < len(KIOSKS) else None
