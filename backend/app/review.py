# Review queue API: stores uncertain kiosk camera frames in the shared store under
# review/queue.json + review/frames/<frame_id>.jpg, lets managers confirm/correct or
# dismiss them, and promotes approved corrections into review/approved/<id>.{jpg,txt,json}
# in YOLO format so ml/scripts/dataset.py includes them in the next retraining run.

import contextlib
import io
import json
import re
import threading
import uuid
from collections import OrderedDict
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import Response
from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel, Field
from store import Store

from . import monitoring, telemetry
from .catalog import read_catalog
from .storage import StoreDep

router = APIRouter()

QUEUE_KEY = "review/queue.json"
FRAMES_PREFIX = "review/frames"
APPROVED_PREFIX = "review/approved"
FRAME_ID_RE = re.compile(r"^[0-9a-f]{32}$")
REVIEW_ID_RE = re.compile(r"^REV-\d{4,}$")

MAX_QUEUE_ITEMS = 100
MAX_RESOLVED_HISTORY = 1000
RESOLVED_RETENTION_S = 30 * 24 * 3600
MAX_UPLOAD_BYTES = 5 * 1024 * 1024
MAX_FRAME_EDGE = 960
IMAGE_CACHE_CONTROL = "private, max-age=31536000, immutable"
MAX_IMAGE_CACHE_BYTES = 16 * 1024 * 1024
VALID_REASONS = {"low_confidence", "ambiguous", "removed_at_kiosk", "manual"}
CORRECTION_ACTIONS = {"approve", "no_product"}

_CACHE_LOCK = threading.Lock()
_FRAME_CACHE: OrderedDict[tuple[str, str, int | None], bytes] = OrderedDict()
_FRAME_CACHE_BYTES = 0


def reset_review_caches() -> None:
    global _FRAME_CACHE_BYTES
    with _CACHE_LOCK:
        _FRAME_CACHE.clear()
        _FRAME_CACHE_BYTES = 0


def _store_id(store: Store) -> str:
    return f"gs://{store.bucket}" if store.bucket else str(store.dir.resolve())


def _cache_get(key: tuple[str, str, int | None]) -> bytes | None:
    with _CACHE_LOCK:
        data = _FRAME_CACHE.get(key)
        if data is not None:
            _FRAME_CACHE.move_to_end(key)
        return data


def _cache_put(key: tuple[str, str, int | None], data: bytes) -> None:
    global _FRAME_CACHE_BYTES
    if len(data) > MAX_IMAGE_CACHE_BYTES // 4:
        return
    with _CACHE_LOCK:
        old = _FRAME_CACHE.pop(key, None)
        if old is not None:
            _FRAME_CACHE_BYTES -= len(old)
        _FRAME_CACHE[key] = data
        _FRAME_CACHE_BYTES += len(data)
        while _FRAME_CACHE_BYTES > MAX_IMAGE_CACHE_BYTES and _FRAME_CACHE:
            _, evicted = _FRAME_CACHE.popitem(last=False)
            _FRAME_CACHE_BYTES -= len(evicted)


def _error(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, "message": message})


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, val))


def _today_start_utc(now: float, tz_offset_min: int) -> float:
    local_now = datetime.fromtimestamp(now, tz=UTC) - timedelta(minutes=tz_offset_min)
    local_midnight = local_now.replace(hour=0, minute=0, second=0, microsecond=0)
    return (local_midnight + timedelta(minutes=tz_offset_min)).timestamp()


def _normalize_jpeg(data: bytes) -> bytes:
    try:
        image = Image.open(io.BytesIO(data))
        image.load()
    except (UnidentifiedImageError, OSError) as exc:
        raise _error(400, "invalid_image", "The upload could not be decoded as an image.") from exc
    image = image.convert("RGB")
    if max(image.size) > MAX_FRAME_EDGE:
        image.thumbnail((MAX_FRAME_EDGE, MAX_FRAME_EDGE), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    image.save(buf, format="JPEG", quality=85, optimize=True)
    return buf.getvalue()


def _resize_jpeg(data: bytes, width: int) -> bytes:
    with Image.open(io.BytesIO(data)) as img:
        if img.width <= width:
            return data
        height = max(1, round(img.height * (width / img.width)))
        resized = img.convert("RGB").resize((width, height), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        resized.save(buf, format="JPEG", quality=82, optimize=True)
        return buf.getvalue()


def _box_to_yolo(box: dict) -> tuple[float, float, float, float] | None:
    x = float(box.get("x", 0.0))
    y = float(box.get("y", 0.0))
    w = float(box.get("w", 0.0))
    h = float(box.get("h", 0.0))
    if w <= 0.0 or h <= 0.0:
        return None
    x1 = _clamp(x / 100.0, 0.0, 1.0)
    y1 = _clamp(y / 100.0, 0.0, 1.0)
    x2 = _clamp((x + w) / 100.0, 0.0, 1.0)
    y2 = _clamp((y + h) / 100.0, 0.0, 1.0)
    bw = x2 - x1
    bh = y2 - y1
    if bw <= 0.001 or bh <= 0.001:
        return None
    cx = _clamp((x1 + x2) / 2.0, 0.0, 1.0)
    cy = _clamp((y1 + y2) / 2.0, 0.0, 1.0)
    return cx, cy, bw, bh


def _empty_queue() -> dict:
    return {"seq": 0, "items": [], "resolved": []}


def _approved_keys(store: Store) -> list[str]:
    return [k for k in store.keys(f"{APPROVED_PREFIX}/") if k.endswith(".json")]


def corrected_today_count(store: Store, today_start_utc: float) -> int:
    doc, _ = monitoring._load(store, QUEUE_KEY, _empty_queue())
    return sum(
        1
        for r in doc.get("resolved", [])
        if r.get("action") in CORRECTION_ACTIONS and float(r.get("at", 0)) >= today_start_utc
    )


def dataset_summary(store: Store) -> dict:
    keys = _approved_keys(store)
    by_sku: dict[str, int] = {}
    negatives = 0
    for key in keys:
        raw = store.get_or_none(key)
        if raw is None:
            continue
        try:
            meta = json.loads(raw)
        except json.JSONDecodeError:
            continue
        sku = meta.get("sku")
        if meta.get("negative"):
            negatives += 1
        elif sku:
            by_sku[sku] = by_sku.get(sku, 0) + 1
    return {"scans": sum(by_sku.values()) + negatives, "bySku": by_sku, "negatives": negatives}


Action = Literal["approve", "dismiss", "no_product"]


class ReviewBox(BaseModel):
    x: float = Field(ge=0, le=100)
    y: float = Field(ge=0, le=100)
    w: float = Field(ge=0, le=100)
    h: float = Field(ge=0, le=100)


class ReviewResolve(BaseModel):
    action: Action = "approve"
    sku: str | None = Field(default=None, max_length=64)
    useForTraining: bool = True
    box: ReviewBox | None = None  # the reviewer's redrawn box, % of the frame; None keeps the model's


@router.get("/review")
def list_review_queue(
    store: StoreDep,
    tzOffset: int = Query(default=0, ge=-840, le=840),
) -> dict:
    now = telemetry.clock()
    doc, _ = monitoring._load(store, QUEUE_KEY, _empty_queue())
    today_start = _today_start_utc(now, tzOffset)
    items = sorted(doc.get("items", []), key=lambda i: float(i.get("at", 0)), reverse=True)
    corrected_today = sum(
        1
        for r in doc.get("resolved", [])
        if r.get("action") in CORRECTION_ACTIONS and float(r.get("at", 0)) >= today_start
    )
    return {
        "items": items,
        "correctedToday": corrected_today,
        "approvedTotal": len(_approved_keys(store)),
    }


@router.post("/review", status_code=201)
async def enqueue_review_scan(
    store: StoreDep,
    file: Annotated[UploadFile, File(...)],
    suggested_sku: Annotated[str, Form()] = "",
    suggested_name: Annotated[str, Form()] = "",
    confidence: Annotated[float, Form()] = 0.0,
    x: Annotated[float, Form()] = 0.0,
    y: Annotated[float, Form()] = 0.0,
    w: Annotated[float, Form()] = 0.0,
    h: Annotated[float, Form()] = 0.0,
    reason: Annotated[str, Form()] = "low_confidence",
    kiosk_id: Annotated[str, Form()] = "",
    kiosk_name: Annotated[str, Form()] = "Kiosk 01",
) -> dict:
    if not (file.content_type or "").startswith("image/"):
        raise _error(415, "unsupported_media_type", "Upload a JPEG or PNG image.")

    raw = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(raw) > MAX_UPLOAD_BYTES:
        raise _error(413, "image_too_large", "Images must be 5 MB or smaller.")

    jpeg = _normalize_jpeg(raw)
    frame_id = uuid.uuid4().hex
    store.put(f"{FRAMES_PREFIX}/{frame_id}.jpg", jpeg)

    catalog = read_catalog(store)
    product = next((p for p in catalog["products"] if p["sku"] == suggested_sku), None)
    resolved_name = (product["name"] if product else suggested_name.strip()) or "Unrecognized item"
    resolved_art = product["art"] if product else "box"
    clean_reason = reason if reason in VALID_REASONS else "low_confidence"
    conf = round(_clamp(float(confidence), 0.0, 1.0), 4)
    box = {
        "x": round(_clamp(float(x), 0.0, 100.0), 2),
        "y": round(_clamp(float(y), 0.0, 100.0), 2),
        "w": round(_clamp(float(w), 0.0, 100.0), 2),
        "h": round(_clamp(float(h), 0.0, 100.0), 2),
    }

    now = telemetry.clock()
    evicted_frames: list[str] = []

    def change(doc: dict) -> dict:
        seq = int(doc.get("seq", 0)) + 1
        doc["seq"] = seq
        item_id = f"REV-{seq:04d}"
        entry = {
            "id": item_id,
            "capture": item_id,
            "frameId": frame_id,
            "at": now,
            "kioskId": kiosk_id[:64],
            "kioskName": (kiosk_name.strip() or "Kiosk 01")[:80],
            "suggestedSku": product["sku"] if product else suggested_sku[:64],
            "suggested": resolved_name,
            "label": resolved_name,
            "confidence": conf,
            "match": round(conf * 100.0, 1),
            "box": box,
            "reason": clean_reason,
            "art": resolved_art,
        }
        items = list(doc.get("items", []))
        items.append(entry)
        if len(items) > MAX_QUEUE_ITEMS:
            overflow = items[:-MAX_QUEUE_ITEMS]
            evicted_frames.extend(old["frameId"] for old in overflow if old.get("frameId"))
            items = items[-MAX_QUEUE_ITEMS:]
        doc["items"] = items
        return entry

    entry = monitoring._update(store, QUEUE_KEY, _empty_queue(), change)
    for old_frame in evicted_frames:
        with contextlib.suppress(Exception):
            store.delete(f"{FRAMES_PREFIX}/{old_frame}.jpg")
    return entry


@router.get("/review/frames/{frame_id}")
def get_review_frame(
    frame_id: str,
    store: StoreDep,
    w: int | None = Query(default=None, ge=64, le=960),
) -> Response:
    if not FRAME_ID_RE.fullmatch(frame_id):
        raise _error(404, "not_found", "Review frame not found.")

    sid = _store_id(store)
    cache_key = (sid, frame_id, w)
    cached = _cache_get(cache_key)
    if cached is not None:
        return Response(content=cached, media_type="image/jpeg", headers={"Cache-Control": IMAGE_CACHE_CONTROL})

    full_key = (sid, frame_id, None)
    data = _cache_get(full_key)
    if data is None:
        data = store.get_or_none(f"{FRAMES_PREFIX}/{frame_id}.jpg")
        if data is None:
            raise _error(404, "not_found", "Review frame not found.")
        _cache_put(full_key, data)

    if w is not None:
        data = _resize_jpeg(data, w)
        _cache_put(cache_key, data)

    return Response(content=data, media_type="image/jpeg", headers={"Cache-Control": IMAGE_CACHE_CONTROL})


def _resolve_item(
    store: Store,
    item_id: str,
    *,
    action: Action,
    sku: str | None,
    use_for_training: bool,
    box: dict | None = None,
    tz_offset_min: int = 0,
) -> dict:
    if not REVIEW_ID_RE.fullmatch(item_id):
        raise _error(404, "not_found", "Review item not found.")

    target_product = None
    if action == "approve":
        if not sku:
            raise _error(400, "sku_required", "Choose a product before saving a correction.")
        catalog = read_catalog(store)
        target_product = next((p for p in catalog["products"] if p["sku"] == sku), None)
        if target_product is None:
            raise _error(400, "unknown_product", f"Unknown product SKU: {sku}")

    doc, _ = monitoring._load(store, QUEUE_KEY, _empty_queue())
    existing = next((i for i in doc.get("items", []) if i.get("id") == item_id), None)
    if existing is None:
        raise _error(404, "not_found", "Review item not found.")

    final_box = existing.get("box")
    if action == "approve" and box is not None:
        if _box_to_yolo(box) is None:
            raise _error(400, "invalid_box", "Draw a box around the product before saving.")
        final_box = {k: round(float(box[k]), 2) for k in ("x", "y", "w", "h")}

    now = telemetry.clock()
    trained = False
    frame_id = existing.get("frameId")
    if action in CORRECTION_ACTIONS and use_for_training and frame_id:
        # A no_product frame is a hard negative: an empty YOLO label teaches "nothing to detect here".
        yolo_box = _box_to_yolo(final_box or {}) if action == "approve" else None
        frame_bytes = store.get_or_none(f"{FRAMES_PREFIX}/{frame_id}.jpg")
        if frame_bytes is not None and (yolo_box is not None or action == "no_product"):
            label = "0 {:.6f} {:.6f} {:.6f} {:.6f}\n".format(*yolo_box) if yolo_box else ""
            store.put(f"{APPROVED_PREFIX}/{item_id}.jpg", frame_bytes)
            store.put(f"{APPROVED_PREFIX}/{item_id}.txt", label.encode())
            approved_meta = {
                "id": item_id,
                "sku": target_product["sku"] if target_product else None,
                "negative": action == "no_product",
                "suggestedSku": existing.get("suggestedSku", ""),
                "confidence": existing.get("confidence", 0.0),
                "reason": existing.get("reason", "low_confidence"),
                "box": final_box if action == "approve" else None,
                "modelBox": existing.get("box"),
                "approvedAt": now,
            }
            store.put(f"{APPROVED_PREFIX}/{item_id}.json", json.dumps(approved_meta, indent=2).encode())
            trained = True

    def change(queue_doc: dict) -> dict | None:
        items = list(queue_doc.get("items", []))
        removed = None
        kept = []
        for entry in items:
            if entry.get("id") == item_id and removed is None:
                removed = entry
            else:
                kept.append(entry)
        if removed is None:
            return None
        queue_doc["items"] = kept
        resolved = [
            r for r in queue_doc.get("resolved", []) if now - float(r.get("at", 0)) <= RESOLVED_RETENTION_S
        ]
        resolved.append(
            {
                "id": item_id,
                "at": now,
                "action": action,
                "sku": target_product["sku"] if target_product else None,
                "trained": trained,
            }
        )
        queue_doc["resolved"] = resolved[-MAX_RESOLVED_HISTORY:]
        return removed

    removed = monitoring._update(store, QUEUE_KEY, _empty_queue(), change)
    if removed is None:
        raise _error(404, "not_found", "Review item not found.")

    if frame_id:
        with contextlib.suppress(Exception):
            store.delete(f"{FRAMES_PREFIX}/{frame_id}.jpg")

    today_start = _today_start_utc(now, tz_offset_min)
    return {
        "id": item_id,
        "action": action,
        "sku": target_product["sku"] if target_product else None,
        "productName": target_product["name"] if target_product else None,
        "trained": trained,
        "correctedToday": corrected_today_count(store, today_start),
        "approvedTotal": len(_approved_keys(store)),
    }


@router.post("/review/{item_id}/resolve")
def resolve_review_item(
    item_id: str,
    body: ReviewResolve,
    store: StoreDep,
    tzOffset: int = Query(default=0, ge=-840, le=840),
) -> dict:
    return _resolve_item(
        store,
        item_id,
        action=body.action,
        sku=body.sku,
        use_for_training=body.useForTraining,
        box=body.box.model_dump() if body.box else None,
        tz_offset_min=tzOffset,
    )


@router.delete("/review/{item_id}")
def dismiss_review_item(
    item_id: str,
    store: StoreDep,
    tzOffset: int = Query(default=0, ge=-840, le=840),
) -> dict:
    return _resolve_item(
        store,
        item_id,
        action="dismiss",
        sku=None,
        use_for_training=False,
        tz_offset_min=tzOffset,
    )


@router.get("/dataset")
def get_dataset_summary(store: StoreDep) -> dict:
    return dataset_summary(store)
