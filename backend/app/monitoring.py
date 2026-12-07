# Monitoring API (issue #27): kiosk heartbeats, kiosk failures, threshold alerts, and the combined
# GET /monitoring the Manager console reads. State that must outlive one Cloud Run instance lives in
# the store under monitoring/:
#   kiosks/<id>.json   last heartbeat per kiosk (online = seen within ONLINE_S)
#   failures.json      kiosk-reported failures, kept FAILURE_RETENTION_S
#   alerts.json        alerts (kept ALERT_RETENTION_S after they resolve) and rules staff silenced
#   recognizer.json    the recognition service's telemetry snapshot (telemetry.py publishes it)
# Request latency and error rate are this process's own rolling window (telemetry.py).
#
# Alert lifecycle: a breached rule opens one Active alert; while it stays breached no duplicate opens.
# When the rule clears, the alert resolves itself. Staff resolving an alert silences its rule until the
# rule clears once, so a still-breached threshold does not immediately reopen what they just closed.

import json
import os
import re
import uuid
from collections.abc import Callable

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from store import PreconditionFailed, Store

from . import inference, telemetry
from .storage import StoreDep

router = APIRouter()

ONLINE_S = 90  # a kiosk heartbeats every 30 s; three missed beats = offline
SNAPSHOT_STALE_S = 90  # the recognizer publishes every 30 s
FAILURE_RETENTION_S = 24 * 3600
ALERT_RETENTION_S = 24 * 3600
MAX_FAILURES = 1000
MAX_WRITE_ATTEMPTS = 5
MIN_SAMPLES = 20  # rate and p95 rules need this many samples before they can fire

KIOSKS = "monitoring/kiosks/"
FAILURES = "monitoring/failures.json"
ALERTS = "monitoring/alerts.json"
KIOSK_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def error(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, "message": message})


def threshold(name: str, default: float) -> float:
    return float(os.environ.get(name, default))


def thresholds() -> dict[str, float]:
    return {
        "api_latency": threshold("AVC_ALERT_API_P95_MS", 1000),
        "api_errors": threshold("AVC_ALERT_ERROR_RATE_PCT", 5),
        "model_latency": threshold("AVC_ALERT_MODEL_P95_MS", 500),
        "low_confidence": threshold("AVC_ALERT_LOW_CONFIDENCE_PCT", 25),
    }


def _load(store: Store, key: str, empty: dict) -> tuple[dict, str | None]:
    data, etag = store.get_with_etag(key)
    return (json.loads(data) if data else empty), etag


def _update(store: Store, key: str, empty: dict, change: Callable[[dict], object]) -> object:
    """Read-modify-write with a conditional write, re-read and re-applied on conflict.
    change() edits the document in place and returns a result; the document is written only if it changed."""
    for _ in range(MAX_WRITE_ATTEMPTS):
        doc, etag = _load(store, key, empty)
        before = json.dumps(doc, sort_keys=True)
        result = change(doc)
        if json.dumps(doc, sort_keys=True) == before:
            return result
        try:
            if etag is None:
                store.put(key, json.dumps(doc).encode(), if_none_match="*" if store.bucket else None)
            else:
                store.put(key, json.dumps(doc).encode(), if_match=etag)
            return result
        except PreconditionFailed:
            continue
    raise error(409, "write_conflict", f"{key} kept changing; try again.")


# --- Kiosks --------------------------------------------------------------------------------------------


class Heartbeat(BaseModel):
    camera_connected: bool
    name: str | None = Field(default=None, max_length=80)


class Failure(BaseModel):
    reason: str = Field(min_length=1, max_length=64)


def _kiosk_id(kiosk_id: str) -> str:
    if not KIOSK_ID.match(kiosk_id):
        raise error(400, "invalid_kiosk_id", "Kiosk IDs are 1-64 letters, digits, '-' or '_'.")
    return kiosk_id


def kiosk_view(record: dict, now: float) -> dict:
    online = now - record["last_seen"] <= ONLINE_S
    return {
        "id": record["id"],
        "name": record.get("name") or record["id"],
        "online": online,
        "cameraConnected": bool(record["camera_connected"]) if online else False,
        "lastSeen": record["last_seen"],
    }


def list_kiosks(store: Store, now: float) -> list[dict]:
    records = [json.loads(store.get(key)) for key in store.keys(KIOSKS) if key.endswith(".json")]
    return sorted((kiosk_view(r, now) for r in records), key=lambda k: k["lastSeen"], reverse=True)


def current_kiosk(kiosks: list[dict]) -> dict | None:
    """The kiosk the console shows: the online one seen most recently, else the last one seen."""
    return next((k for k in kiosks if k["online"]), kiosks[0] if kiosks else None)


def failures_24h(store: Store, now: float) -> int:
    doc, _ = _load(store, FAILURES, {"failures": []})
    return sum(1 for f in doc["failures"] if now - f["at"] <= FAILURE_RETENTION_S)


# --- Model status ---------------------------------------------------------------------------------------


def model_status(store: Store, now: float) -> dict:
    """Model inference health. This process's own telemetry when it serves recognition (local dev, the
    recognition VM itself); otherwise the recognizer's published snapshot, offline once it goes stale."""
    if inference.model_loaded():
        snap = telemetry.snapshot(model_loaded=True)
        source = "local"
    else:
        data, _ = store.get_with_etag(telemetry.SNAPSHOT_KEY)
        snap = json.loads(data) if data else None
        source = "snapshot"
    if snap is None:
        return {"status": None, "ready": None, "latencyMs": None, "lowConfidenceRate": None, "reportedAt": None,
                "inferences": 0, "scans": 0, "source": None}
    age = now - snap["reported_at"]
    if age > SNAPSHOT_STALE_S:
        status = "offline"
    elif not snap["model_loaded"]:
        status = "attention"  # reachable, but no checkpoint loaded: /recognize answers 503
    else:
        status = "ready"
    fresh = status != "offline"
    m = snap["model"]
    return {
        "status": status,
        "ready": status == "ready",
        "latencyMs": m["latency_p95_ms"] if fresh else None,
        "lowConfidenceRate": m["low_confidence_rate_pct"] if fresh else None,
        "inferences": m["inferences"] if fresh else 0,
        "scans": m["scans"] if fresh else 0,
        "reportedAt": snap["reported_at"],
        "ageS": round(age),
        "source": source,
    }


def api_status() -> dict:
    a = telemetry.telemetry.summary()["api"]
    return {"healthy": True, "latencyMs": a["latency_p95_ms"], "errorRate": a["error_rate_pct"], "requests": a["requests"]}


# --- Alert rules ------------------------------------------------------------------------------------------
# Each rule returns (breached, description). breached is None when there is not enough data to judge:
# that neither opens nor resolves an alert.

RULES = {
    "api_latency": ("Application API", "API latency is high"),
    "api_errors": ("Application API", "API error rate is high"),
    "model_latency": ("Model inference", "Inference is slow"),
    "low_confidence": ("Model inference", "Many low-confidence scans"),
    "camera_disconnected": ("Kiosk & camera", "Camera disconnected"),
    "model_unreachable": ("Model inference", "Recognition service unreachable"),
}


def check_rules(ctx: dict) -> dict[str, tuple[bool | None, str]]:
    t = thresholds()
    api, model, kiosk = ctx["api"], ctx["model"], ctx["kiosk"]
    results: dict[str, tuple[bool | None, str]] = {}

    if api["requests"] >= MIN_SAMPLES:
        results["api_latency"] = (
            api["latencyMs"] > t["api_latency"],
            f"p95 request latency is {api['latencyMs']} ms (limit {t['api_latency']:g} ms) over the last 15 minutes.",
        )
        results["api_errors"] = (
            api["errorRate"] > t["api_errors"],
            f"{api['errorRate']}% of requests failed (limit {t['api_errors']:g}%) over the last 15 minutes.",
        )
    else:
        results["api_latency"] = results["api_errors"] = (None, "")

    if model["status"] != "offline" and model["inferences"] >= MIN_SAMPLES:
        results["model_latency"] = (
            model["latencyMs"] > t["model_latency"],
            f"p95 inference time is {model['latencyMs']} ms (limit {t['model_latency']:g} ms) over the last 15 minutes.",
        )
    else:
        results["model_latency"] = (None, "")

    if model["status"] != "offline" and model["scans"] >= MIN_SAMPLES:
        results["low_confidence"] = (
            model["lowConfidenceRate"] > t["low_confidence"],
            f"{model['lowConfidenceRate']}% of product scans were low-confidence (limit {t['low_confidence']:g}%).",
        )
    else:
        results["low_confidence"] = (None, "")

    online = kiosk is not None and kiosk["online"]
    name = kiosk["name"] if kiosk else "The kiosk"
    results["camera_disconnected"] = (
        online and not kiosk["cameraConnected"],
        f"{name} is online but its camera is not connected.",
    )
    # The VM stops itself after 15 idle minutes by design, so an unreachable recognizer only matters
    # while a kiosk is open and trying to scan.
    if model["status"] == "offline":
        desc = f"The recognition service has not reported for {model['ageS']} s while {name} is online."
    else:
        desc = f"The recognition service has not reported while {name} is online."
    results["model_unreachable"] = (online and model["status"] == "offline", desc)
    return results


def apply_rules(doc: dict, results: dict[str, tuple[bool | None, str]], now: float) -> None:
    alerts: list[dict] = doc.setdefault("alerts", [])
    silenced: list[str] = doc.setdefault("silenced", [])
    for rule, (breached, desc) in results.items():
        if breached is None:
            continue
        active = next((a for a in alerts if a["rule"] == rule and a["status"] == "Active"), None)
        if breached:
            if active is None and rule not in silenced:
                source, title = RULES[rule]
                alerts.append({
                    "id": uuid.uuid4().hex[:12], "rule": rule, "title": title, "desc": desc, "source": source,
                    "detected": now, "status": "Active", "resolvedAt": None, "resolvedBy": None,
                })
        else:
            if rule in silenced:
                silenced.remove(rule)
            if active is not None:
                active.update(status="Resolved", resolvedAt=now, resolvedBy="system",
                              desc="Threshold returned to normal.")
    doc["alerts"] = [
        a for a in alerts if a["status"] == "Active" or now - (a["resolvedAt"] or a["detected"]) <= ALERT_RETENTION_S
    ]


def resolve(doc: dict, alert_id: str, now: float) -> dict | None:
    alert = next((a for a in doc.setdefault("alerts", []) if a["id"] == alert_id), None)
    if alert is None:
        return None
    if alert["status"] == "Active":
        alert.update(status="Resolved", resolvedAt=now, resolvedBy="staff", desc="Marked resolved by staff.")
        silenced = doc.setdefault("silenced", [])
        if alert["rule"] not in silenced:
            silenced.append(alert["rule"])
    return alert


def evaluate(store: Store, now: float | None = None) -> dict:
    """Gather everything the console shows, apply the alert rules, and persist the alert changes."""
    now = telemetry.clock() if now is None else now
    kiosks = list_kiosks(store, now)
    kiosk = current_kiosk(kiosks)
    ctx = {"api": api_status(), "model": model_status(store, now), "kiosk": kiosk}
    results = check_rules(ctx)

    def change(doc: dict) -> list[dict]:
        apply_rules(doc, results, now)
        return doc["alerts"]

    alerts = _update(store, ALERTS, {"alerts": [], "silenced": []}, change)
    if kiosk is not None:
        from .overview import record_health_sample

        record_health_sample(
            store,
            online=bool(kiosk["online"]),
            camera=bool(kiosk["cameraConnected"]),
            api_ms=ctx["api"].get("latencyMs"),
            model_ms=ctx["model"].get("latencyMs"),
            now=now,
        )
    # Model card: "Needs attention" also when its own thresholds are breached.
    model = ctx["model"]
    if model["status"] == "ready" and any(results[r][0] for r in ("model_latency", "low_confidence")):
        model = model | {"status": "attention", "ready": False}
    return {
        "kiosk": (kiosk or {"id": None, "name": None, "online": False, "cameraConnected": None, "lastSeen": None})
        | {"failures24h": failures_24h(store, now)},
        "kiosks": kiosks,
        "api": ctx["api"],
        "model": model,
        "alerts": sorted(alerts, key=lambda a: a["detected"], reverse=True),
        "thresholds": thresholds(),
        "generatedAt": now,
    }


# --- Routes ------------------------------------------------------------------------------------------------


@router.get("/metrics/summary")
def metrics_summary() -> dict:
    """This process's rolling 15-minute telemetry (the recognition service's live numbers)."""
    return telemetry.snapshot(model_loaded=inference.model_loaded())


@router.get("/monitoring")
def monitoring(store: StoreDep) -> dict:
    return evaluate(store)


@router.get("/kiosks")
def kiosks(store: StoreDep) -> list[dict]:
    return list_kiosks(store, telemetry.clock())


@router.post("/kiosks/{kiosk_id}/heartbeat")
def heartbeat(kiosk_id: str, beat: Heartbeat, store: StoreDep) -> dict:
    kiosk_id = _kiosk_id(kiosk_id)
    now = telemetry.clock()
    record = {"id": kiosk_id, "name": beat.name, "camera_connected": beat.camera_connected, "last_seen": now}
    store.put(f"{KIOSKS}{kiosk_id}.json", json.dumps(record).encode())
    evaluate(store, now)  # alerts open even when no one has the console open
    return kiosk_view(record, now)


@router.post("/kiosks/{kiosk_id}/failures", status_code=201)
def report_failure(kiosk_id: str, failure: Failure, store: StoreDep) -> dict:
    kiosk_id = _kiosk_id(kiosk_id)
    now = telemetry.clock()

    def change(doc: dict) -> int:
        kept = [f for f in doc["failures"] if now - f["at"] <= FAILURE_RETENTION_S]
        kept.append({"at": now, "kiosk": kiosk_id, "reason": failure.reason})
        doc["failures"] = kept[-MAX_FAILURES:]
        return len(doc["failures"])

    return {"failures24h": _update(store, FAILURES, {"failures": []}, change)}


@router.post("/alerts/{alert_id}/resolve")
def resolve_alert(alert_id: str, store: StoreDep) -> dict:
    now = telemetry.clock()
    alert = _update(store, ALERTS, {"alerts": [], "silenced": []}, lambda doc: resolve(doc, alert_id, now))
    if alert is None:
        raise error(404, "alert_not_found", f"No alert {alert_id} in the last 24 hours.")
    return alert
