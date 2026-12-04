import asyncio
import json

import pytest
from httpx import ASGITransport, AsyncClient
from store import Store

from app import inference, monitoring, telemetry
from app.main import app
from app.storage import get_store
from app.telemetry import RollingWindow, Telemetry, percentile


class Clock:
    def __init__(self, t=1_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


@pytest.fixture
def clock(monkeypatch):
    c = Clock()
    monkeypatch.setattr(telemetry, "clock", c)
    return c


@pytest.fixture(autouse=True)
def _isolated(monkeypatch):
    # Each test starts with empty telemetry and no model loaded in this process.
    telemetry.telemetry.reset()
    monkeypatch.setattr(inference, "model_loaded", lambda: False)
    yield
    telemetry.telemetry.reset()


@pytest.fixture
def store(tmp_path):
    return Store(str(tmp_path))


def call(method, path, store, **kwargs):
    async def run():
        app.dependency_overrides[get_store] = lambda: store
        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
                return await client.request(method, path, **kwargs)
        finally:
            app.dependency_overrides.clear()

    return asyncio.run(run())


def publish(store, at, *, loaded=True, inferences=0, latency=None, scans=0, low=None):
    snap = {
        "window_s": 900,
        "api": {"requests": 0, "latency_p95_ms": None, "error_rate_pct": None},
        "model": {"inferences": inferences, "latency_p95_ms": latency, "scans": scans, "low_confidence_rate_pct": low},
        "model_loaded": loaded,
        "reported_at": at,
    }
    store.put(telemetry.SNAPSHOT_KEY, json.dumps(snap).encode())


# --- Rolling calculations ------------------------------------------------------------------------------


def test_percentile_nearest_rank():
    assert percentile([], 95) is None
    assert percentile([5], 95) == 5
    assert percentile(list(range(1, 101)), 95) == 95
    assert percentile([10, 20, 30, 40], 50) == 20


def test_rolling_window_drops_samples_older_than_15_minutes(clock):
    window = RollingWindow()
    window.add(1)
    clock.t += 600
    window.add(2)
    assert window.values() == [1, 2]
    clock.t += 301  # the first sample is now 901 s old
    assert window.values() == [2]
    clock.t += 900
    assert window.values() == []


def test_summary_p95_error_rate_and_low_confidence(clock):
    t = Telemetry()
    for ms in range(1, 101):
        t.record_request(ms, error=ms > 90)  # 10 of 100 fail
    for ms in (20, 30, 400):
        t.record_inference(ms)
    for conf in (0.9, 0.8, 0.4, None, None):  # empty frames are not scans
        t.record_scan(conf)
    s = t.summary()
    assert s["api"] == {"requests": 100, "latency_p95_ms": 95, "error_rate_pct": 10.0}
    assert s["model"] == {"inferences": 3, "latency_p95_ms": 400, "scans": 3, "low_confidence_rate_pct": 33.3}

    clock.t += 901
    s = t.summary()
    assert s["api"] == {"requests": 0, "latency_p95_ms": None, "error_rate_pct": None}
    assert s["model"]["low_confidence_rate_pct"] is None


def test_middleware_tracks_requests_but_not_health(store, clock):
    call("GET", "/health", store)
    assert telemetry.telemetry.summary()["api"]["requests"] == 0
    call("GET", "/kiosks", store)
    call("GET", "/products-that-do-not-exist", store)  # 404 counts as a request, not an error
    api = telemetry.telemetry.summary()["api"]
    assert api["requests"] == 2
    assert api["error_rate_pct"] == 0.0


# --- Heartbeats -------------------------------------------------------------------------------------------


def test_heartbeat_expires_after_90_seconds(store, clock):
    r = call("POST", "/kiosks/kiosk-1/heartbeat", store, json={"camera_connected": True, "name": "Kiosk 01"})
    assert r.status_code == 200
    assert r.json()["online"] is True

    clock.t += 90
    kiosk = call("GET", "/kiosks", store).json()[0]
    assert (kiosk["online"], kiosk["cameraConnected"], kiosk["name"]) == (True, True, "Kiosk 01")

    clock.t += 1
    kiosk = call("GET", "/kiosks", store).json()[0]
    assert (kiosk["online"], kiosk["cameraConnected"]) == (False, False)


def test_heartbeat_rejects_bad_kiosk_id(store, clock):
    r = call("POST", "/kiosks/..%2Fescape/heartbeat", store, json={"camera_connected": True})
    assert r.status_code in (400, 404)


def test_failures_count_over_24_hours(store, clock):
    call("POST", "/kiosks/k1/failures", store, json={"reason": "network"})
    clock.t += 3600
    assert call("POST", "/kiosks/k1/failures", store, json={"reason": "model_unavailable"}).json() == {"failures24h": 2}
    assert call("GET", "/monitoring", store).json()["kiosk"]["failures24h"] == 2
    clock.t += 23 * 3600 + 1  # the first failure is now just over 24 h old
    assert call("GET", "/monitoring", store).json()["kiosk"]["failures24h"] == 1


# --- Alert lifecycle -------------------------------------------------------------------------------------------


def active(body, rule):
    return [a for a in body["alerts"] if a["rule"] == rule and a["status"] == "Active"]


def test_camera_alert_opens_once_and_resolves_itself(store, clock):
    publish(store, clock.t)
    call("POST", "/kiosks/k1/heartbeat", store, json={"camera_connected": False, "name": "Kiosk 01"})
    clock.t += 30
    call("POST", "/kiosks/k1/heartbeat", store, json={"camera_connected": False, "name": "Kiosk 01"})
    body = call("GET", "/monitoring", store).json()
    assert len(active(body, "camera_disconnected")) == 1  # no duplicate while still breached
    assert "Kiosk 01" in active(body, "camera_disconnected")[0]["desc"]

    call("POST", "/kiosks/k1/heartbeat", store, json={"camera_connected": True})
    alert = next(a for a in call("GET", "/monitoring", store).json()["alerts"] if a["rule"] == "camera_disconnected")
    assert (alert["status"], alert["resolvedBy"]) == ("Resolved", "system")


def test_resolved_alert_stays_resolved_after_reload(store, clock):
    publish(store, clock.t)
    call("POST", "/kiosks/k1/heartbeat", store, json={"camera_connected": False})
    alert = active(call("GET", "/monitoring", store).json(), "camera_disconnected")[0]

    r = call("POST", f"/alerts/{alert['id']}/resolve", store)
    assert r.status_code == 200
    assert r.json()["status"] == "Resolved"

    # Still breached: a reload (and further heartbeats) must not reopen what staff just closed.
    clock.t += 30
    call("POST", "/kiosks/k1/heartbeat", store, json={"camera_connected": False})
    body = call("GET", "/monitoring", store).json()
    assert active(body, "camera_disconnected") == []
    assert next(a for a in body["alerts"] if a["id"] == alert["id"])["status"] == "Resolved"

    # Once the rule clears, a new breach opens a new alert.
    call("POST", "/kiosks/k1/heartbeat", store, json={"camera_connected": True})
    call("POST", "/kiosks/k1/heartbeat", store, json={"camera_connected": False})
    reopened = active(call("GET", "/monitoring", store).json(), "camera_disconnected")
    assert len(reopened) == 1 and reopened[0]["id"] != alert["id"]


def test_resolve_unknown_alert_is_404(store, clock):
    assert call("POST", "/alerts/nope/resolve", store).status_code == 404


def test_resolved_alerts_are_dropped_after_24_hours(store, clock):
    publish(store, clock.t)
    call("POST", "/kiosks/k1/heartbeat", store, json={"camera_connected": False})
    call("POST", "/kiosks/k1/heartbeat", store, json={"camera_connected": True})
    assert len(call("GET", "/monitoring", store).json()["alerts"]) == 1
    clock.t += 24 * 3600 + 1
    assert call("GET", "/monitoring", store).json()["alerts"] == []


def test_threshold_rules_need_enough_samples(store, clock, monkeypatch):
    monkeypatch.setenv("AVC_ALERT_API_P95_MS", "100")
    for _ in range(monitoring.MIN_SAMPLES - 2):  # the /monitoring call itself adds one more
        telemetry.telemetry.record_request(500, error=False)
    assert active(call("GET", "/monitoring", store).json(), "api_latency") == []
    telemetry.telemetry.record_request(500, error=False)
    body = call("GET", "/monitoring", store).json()
    assert len(active(body, "api_latency")) == 1
    assert body["api"]["latencyMs"] >= 100


def test_model_thresholds_open_alerts_and_flag_the_card(store, clock):
    publish(store, clock.t, inferences=50, latency=900, scans=40, low=40.0)
    body = call("GET", "/monitoring", store).json()
    assert {a["rule"] for a in body["alerts"]} == {"model_latency", "low_confidence"}
    assert body["model"]["status"] == "attention"
    assert body["model"]["latencyMs"] == 900


# --- Recognition service unreachable --------------------------------------------------------------------------


def test_stale_snapshot_shows_model_offline_without_breaking_the_rest(store, clock):
    publish(store, clock.t)
    call("POST", "/kiosks/k1/heartbeat", store, json={"camera_connected": False})
    call("POST", "/kiosks/k1/failures", store, json={"reason": "network"})
    assert call("GET", "/monitoring", store).json()["model"]["status"] == "ready"

    clock.t += monitoring.SNAPSHOT_STALE_S + 1  # the recognition VM stopped publishing
    call("POST", "/kiosks/k1/heartbeat", store, json={"camera_connected": False})
    r = call("GET", "/monitoring", store)
    assert r.status_code == 200
    body = r.json()
    assert body["model"]["status"] == "offline"
    assert body["model"]["ready"] is False
    assert body["model"]["latencyMs"] is None
    assert body["kiosk"]["online"] is True
    assert body["kiosk"]["failures24h"] == 1
    assert {a["rule"] for a in active(body, "camera_disconnected") + active(body, "model_unreachable")} == {
        "camera_disconnected",
        "model_unreachable",
    }


def test_unreachable_recognizer_does_not_alert_without_an_open_kiosk(store, clock):
    publish(store, clock.t - 3600)  # the VM idle-stopped an hour ago; nobody is at the kiosk
    body = call("GET", "/monitoring", store).json()
    assert body["model"]["status"] == "offline"
    assert body["alerts"] == []


def test_no_snapshot_means_no_data(store, clock):
    body = call("GET", "/monitoring", store).json()
    assert body["model"]["status"] is None
    assert body["kiosk"]["online"] is False


def test_reachable_recognizer_without_a_model_needs_attention(store, clock):
    publish(store, clock.t, loaded=False)
    assert call("GET", "/monitoring", store).json()["model"]["status"] == "attention"


def test_local_model_uses_this_process_telemetry(store, clock, monkeypatch):
    monkeypatch.setattr(inference, "model_loaded", lambda: True)
    telemetry.telemetry.record_inference(42)
    model = call("GET", "/monitoring", store).json()["model"]
    assert (model["status"], model["latencyMs"], model["source"]) == ("ready", 42, "local")


def test_metrics_summary_endpoint(store, clock):
    telemetry.telemetry.record_inference(12)
    body = call("GET", "/metrics/summary", store).json()
    assert body["model"]["latency_p95_ms"] == 12
    assert body["model_loaded"] is False
    assert body["reported_at"] == clock.t


def test_publisher_survives_store_errors(clock):
    written = []

    def write(data):
        if not written:
            written.append(None)
            raise OSError("bucket unreachable")
        written.append(json.loads(data))

    publisher = telemetry.SnapshotPublisher(write, lambda: True)
    publisher.publish_once()  # logs, does not raise
    publisher.publish_once()
    assert written[1]["model_loaded"] is True
