# Overview & checkout tracking API: stores completed kiosk checkouts in the shared store
# under monitoring/checkouts.json (no database needed) and aggregates today's KPIs,
# hourly chart buckets, and recent checkouts for GET /overview.

import logging
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field
from store import PreconditionFailed, Store

from . import monitoring, review, telemetry
from .storage import StoreDep

logger = logging.getLogger(__name__)
router = APIRouter()

CHECKOUTS = "monitoring/checkouts.json"
HISTORY = "monitoring/history.json"
CHECKOUT_RETENTION_S = 30 * 24 * 3600
HISTORY_RETENTION_S = 24 * 3600
HISTORY_SAMPLE_INTERVAL_S = 300  # at most 1 persisted sample every 5 minutes (~288 points/24h)
MAX_CHECKOUTS = 2000
MAX_HISTORY = 320
RECENT_LIMIT = 20


class CheckoutItem(BaseModel):
    sku: str = Field(default="", max_length=64)
    name: str = Field(min_length=1, max_length=120)
    qty: int = Field(ge=1, le=999)
    price: float = Field(ge=0, le=100_000)


class CheckoutCreate(BaseModel):
    kioskId: str = Field(min_length=1, max_length=64)
    kioskName: str = Field(default="Kiosk 01", max_length=80)
    items: list[CheckoutItem] = Field(min_length=1, max_length=200)
    durationSeconds: float = Field(default=0, ge=0, le=3600)
    edited: bool = False
    staffAssisted: bool = False


def _hour_label(hour: int) -> str:
    h = hour % 24
    if h == 0:
        return "12 AM"
    if h < 12:
        return f"{h} AM"
    if h == 12:
        return "12 PM"
    return f"{h - 12} PM"


def _local_dt(epoch_s: float, tz_offset_min: int) -> datetime:
    # JS Date.getTimezoneOffset() returns minutes WEST of UTC (e.g. 300 for UTC-5).
    return datetime.fromtimestamp(epoch_s, tz=UTC) - timedelta(minutes=tz_offset_min)


def _today_bounds(now: float, tz_offset_min: int) -> tuple[float, int]:
    local_now = _local_dt(now, tz_offset_min)
    local_midnight = local_now.replace(hour=0, minute=0, second=0, microsecond=0)
    today_start_utc = (local_midnight + timedelta(minutes=tz_offset_min)).timestamp()
    return today_start_utc, local_now.hour


def _item_summary(items: list[dict], item_count: int) -> str:
    noun = "item" if item_count == 1 else "items"
    names = [i["name"] for i in items if i.get("name")]
    if not names:
        return f"{item_count} {noun}"
    preview = ", ".join(names[:2])
    if len(names) > 2:
        preview += f" +{len(names) - 2}"
    return f"{item_count} {noun} · {preview}"


def record_health_sample(
    store: Store,
    *,
    online: bool,
    camera: bool,
    api_ms: int | None = None,
    model_ms: int | None = None,
    now: float | None = None,
) -> None:
    """Persist a lightweight health/uptime sample (throttled to one every 5 min, 24h window)."""
    ts = telemetry.clock() if now is None else now

    def change(doc: dict) -> None:
        samples: list[dict] = doc.get("samples", [])
        if samples:
            last = samples[-1]
            # Always record immediately on state transitions (online/camera flip); otherwise throttle.
            same_state = bool(last.get("online")) == online and bool(last.get("camera")) == camera
            if same_state and ts - float(last.get("at", 0)) < HISTORY_SAMPLE_INTERVAL_S:
                return
        kept = [s for s in samples if ts - float(s.get("at", 0)) <= HISTORY_RETENTION_S]
        kept.append(
            {
                "at": ts,
                "online": bool(online),
                "camera": bool(camera),
                "apiMs": api_ms,
                "modelMs": model_ms,
            }
        )
        doc["samples"] = kept[-MAX_HISTORY:]

    try:
        monitoring._update(store, HISTORY, {"samples": []}, change)
    except (HTTPException, PreconditionFailed, OSError) as exc:
        # Best-effort: never break heartbeats or monitoring reads if a concurrent write conflicts.
        logger.debug("Skipping health history sample write: %s", exc)


def _build_uptime(store: Store, tz_offset_min: int, ts: float, model: dict) -> dict:
    doc, _ = monitoring._load(store, HISTORY, {"samples": []})
    samples = [s for s in doc.get("samples", []) if ts - float(s.get("at", 0)) <= HISTORY_RETENTION_S]

    # Include the current live kiosk snapshot so the latest hour reflects live state right away.
    kiosks = monitoring.list_kiosks(store, ts)
    kiosk = monitoring.current_kiosk(kiosks)
    api = monitoring.api_status()
    if kiosk is not None:
        live_sample = {
            "at": ts,
            "online": bool(kiosk.get("online")),
            "camera": bool(kiosk.get("cameraConnected")),
            "apiMs": api.get("latencyMs"),
            "modelMs": model.get("latencyMs"),
        }
        if not samples or ts - float(samples[-1].get("at", 0)) >= 60:
            samples = [*samples, live_sample]

    if not samples:
        return {
            "uptimePct": None,
            "avgLatencyMs": None,
            "labels": [],
            "values": [],
            "latencies": [],
            "strip": [],
        }

    # Build a 12-hour rolling window ending at the current local hour.
    local_now = _local_dt(ts, tz_offset_min)
    current_slot_local = local_now.replace(minute=0, second=0, microsecond=0)
    slot_starts = [
        (current_slot_local - timedelta(hours=11 - i) + timedelta(minutes=tz_offset_min)).timestamp()
        for i in range(12)
    ]
    earliest_sample = min(float(s["at"]) for s in samples)

    labels: list[str] = []
    values: list[float | None] = []
    latencies: list[int | None] = []
    strip: list[dict] = []

    for slot_start in slot_starts:
        slot_end = slot_start + 3600
        label = _hour_label(_local_dt(slot_start, tz_offset_min).hour)
        labels.append(label)
        bucket = [s for s in samples if slot_start <= float(s["at"]) < slot_end]
        if bucket:
            up_count = sum(1 for s in bucket if s.get("online"))
            cam_count = sum(1 for s in bucket if s.get("online") and s.get("camera"))
            pct = round(up_count / len(bucket) * 100, 1)
            lats = [int(v) for s in bucket if (v := s.get("modelMs") or s.get("apiMs")) is not None]
            avg_lat = round(sum(lats) / len(lats)) if lats else None
            state = "down" if pct == 0 else ("degraded" if cam_count < up_count or pct < 100 else "up")
            values.append(pct)
            latencies.append(avg_lat)
            strip.append({"label": label, "state": state, "pct": pct})
        elif slot_end <= earliest_sample:
            values.append(None)
            latencies.append(None)
            strip.append({"label": label, "state": "empty", "pct": None})
        else:
            # After monitoring started, an hour with zero heartbeats means the kiosk was offline.
            values.append(0.0)
            latencies.append(None)
            strip.append({"label": label, "state": "down", "pct": 0.0})

    observed = [v for v in values if v is not None]
    overall_pct = round(sum(observed) / len(observed), 1) if observed else None
    all_lats = [v for v in latencies if v is not None]
    avg_latency = round(sum(all_lats) / len(all_lats)) if all_lats else None

    return {
        "uptimePct": overall_pct,
        "avgLatencyMs": avg_latency,
        "labels": labels,
        "values": values,
        "latencies": latencies,
        "strip": strip,
    }


def record_checkout(store: Store, body: CheckoutCreate, now: float | None = None) -> dict:
    ts = telemetry.clock() if now is None else now
    item_count = sum(i.qty for i in body.items)
    total = round(sum(i.qty * i.price for i in body.items), 2)
    duration = max(1, round(body.durationSeconds))
    status: Literal["Completed", "Adjusted", "Assisted"] = (
        "Assisted" if body.staffAssisted else ("Adjusted" if body.edited else "Completed")
    )

    def change(doc: dict) -> dict:
        seq = int(doc.get("seq", 0)) + 1
        doc["seq"] = seq
        record = {
            "id": f"CHK-{seq:04d}",
            "at": ts,
            "kioskId": body.kioskId,
            "kioskName": body.kioskName,
            "items": [i.model_dump() for i in body.items],
            "itemCount": item_count,
            "total": total,
            "durationSeconds": duration,
            "edited": body.edited,
            "staffAssisted": body.staffAssisted,
            "status": status,
        }
        kept = [c for c in doc.get("checkouts", []) if ts - c["at"] <= CHECKOUT_RETENTION_S]
        kept.append(record)
        doc["checkouts"] = kept[-MAX_CHECKOUTS:]
        return record

    return monitoring._update(store, CHECKOUTS, {"seq": 0, "checkouts": []}, change)


def build_overview(store: Store, tz_offset_min: int = 0, now: float | None = None) -> dict:
    ts = telemetry.clock() if now is None else now
    doc, _ = monitoring._load(store, CHECKOUTS, {"seq": 0, "checkouts": []})
    all_checkouts: list[dict] = doc.get("checkouts", [])

    today_start, current_hour = _today_bounds(ts, tz_offset_min)
    today = [c for c in all_checkouts if c["at"] >= today_start]

    checkouts_today = len(today)
    revenue_today = round(sum(float(c.get("total", 0)) for c in today), 2)
    items_today = sum(int(c.get("itemCount", 0)) for c in today)
    avg_seconds = (
        round(sum(float(c.get("durationSeconds", 0)) for c in today) / checkouts_today)
        if checkouts_today
        else None
    )

    # Recognition rate: prefer live model telemetry when available, otherwise clean-scan checkout %.
    model = monitoring.model_status(store, ts)
    recognition_rate: str | None = None
    recognition_source: str | None = None
    if model.get("lowConfidenceRate") is not None and model.get("scans", 0) > 0:
        recognition_rate = f"{round(100.0 - float(model['lowConfidenceRate']), 1):g}%"
        recognition_source = "live"
    elif checkouts_today > 0:
        clean = sum(1 for c in today if not c.get("edited") and not c.get("staffAssisted"))
        recognition_rate = f"{round(clean / checkouts_today * 100, 1):g}%"
        recognition_source = "checkouts"

    # Build hourly chart buckets across today's active window when we have checkouts today.
    if today:
        counts_by_hour: dict[int, int] = {}
        rev_by_hour: dict[int, float] = {}
        items_by_hour: dict[int, int] = {}
        for c in today:
            h = _local_dt(c["at"], tz_offset_min).hour
            counts_by_hour[h] = counts_by_hour.get(h, 0) + 1
            rev_by_hour[h] = round(rev_by_hour.get(h, 0.0) + float(c.get("total", 0)), 2)
            items_by_hour[h] = items_by_hour.get(h, 0) + int(c.get("itemCount", 0))

        first_h = min(counts_by_hour)
        last_h = max(max(counts_by_hour), current_hour)
        start_h = min(first_h, max(0, last_h - 11))
        end_h = max(last_h, min(23, start_h + 11))
        hours = list(range(start_h, end_h + 1))
        chart = {
            "labels": [_hour_label(h) for h in hours],
            "heights": [counts_by_hour.get(h, 0) for h in hours],
            "revenues": [rev_by_hour.get(h, 0.0) for h in hours],
            "items": [items_by_hour.get(h, 0) for h in hours],
        }
    else:
        chart = {"labels": [], "heights": [], "revenues": [], "items": []}

    recent = sorted(all_checkouts, key=lambda c: c["at"], reverse=True)[:RECENT_LIMIT]
    recent_rows = [
        {
            "id": c["id"],
            "at": c["at"],
            "kioskName": c.get("kioskName", "Kiosk 01"),
            "items": _item_summary(c.get("items", []), int(c.get("itemCount", 0))),
            "itemCount": int(c.get("itemCount", 0)),
            "total": float(c.get("total", 0)),
            "durationSeconds": int(c.get("durationSeconds", 0)),
            "duration": f"{int(c.get('durationSeconds', 0))}s",
            "status": c.get("status", "Completed"),
        }
        for c in recent
    ]

    edited_today = sum(1 for c in today if c.get("edited") or c.get("staffAssisted"))
    review_corrected = review.corrected_today_count(store, today_start)

    return {
        "checkoutsToday": checkouts_today,
        "revenueToday": revenue_today,
        "itemsToday": items_today,
        "recognitionRate": recognition_rate,
        "recognitionSource": recognition_source,
        "avgCheckoutSeconds": avg_seconds,
        "correctedToday": edited_today + review_corrected,
        "chart": chart,
        "uptime": _build_uptime(store, tz_offset_min, ts, model),
        "checkouts": recent_rows,
    }


@router.post("/checkouts", status_code=201)
def create_checkout(body: CheckoutCreate, store: StoreDep) -> dict:
    return record_checkout(store, body)


@router.get("/overview")
def overview(
    store: StoreDep,
    tzOffset: int = Query(default=0, ge=-840, le=840),
) -> dict:
    return build_overview(store, tz_offset_min=tzOffset)
