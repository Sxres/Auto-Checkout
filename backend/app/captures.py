# Capture API (issue #14): products, capture creation with a signed GCS POST, and
# capture status derived from which objects exist (no database). Storage is AVC_STORE:
# a GCS bucket or a local directory with the same layout, via the shared Store.

import io
import json
import re
import threading
import uuid
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from typing import Annotated

from fastapi import APIRouter, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import Response
from PIL import Image, UnidentifiedImageError
from store import Store, now

from .catalog import read_catalog
from .schemas import CaptureRequest
from .storage import StoreDep

router = APIRouter()

KINDS = ("train", "val", "swipe")
SOURCE_CONTENT_TYPE = "video/webm"
MIN_UPLOAD_BYTES = 1024
MAX_UPLOAD_BYTES = 100 * 1024 * 1024
UPLOAD_EXPIRES_IN = 900
CAPTURE_ID_RE = re.compile(r"[0-9a-f]{32}")
IMAGE_NAME_RE = re.compile(r"[0-9]{4,6}\.jpg")

IMAGE_CACHE_CONTROL = "private, max-age=31536000, immutable"
MAX_IMAGE_CACHE_BYTES = 32 * 1024 * 1024
FETCH_WORKERS = 12

# In-memory caches for immutable objects (capture.json, manifest.json, and frame JPEGs).
# Keyed by store root so separate buckets/directories never collide.
_CACHE_LOCK = threading.Lock()
_CAPTURE_META: dict[tuple[str, str], dict] = {}
_MANIFEST_CACHE: dict[tuple[str, str], dict] = {}
_IMAGE_CACHE: OrderedDict[tuple[str, str, str, int | None], bytes] = OrderedDict()
_IMAGE_CACHE_BYTES = 0


def reset_capture_caches() -> None:
    global _IMAGE_CACHE_BYTES
    with _CACHE_LOCK:
        _CAPTURE_META.clear()
        _MANIFEST_CACHE.clear()
        _IMAGE_CACHE.clear()
        _IMAGE_CACHE_BYTES = 0


def _store_id(store: Store) -> str:
    return f"gs://{store.bucket}" if store.bucket else str(store.dir.resolve())


def _cache_get_image(key: tuple[str, str, str, int | None]) -> bytes | None:
    with _CACHE_LOCK:
        data = _IMAGE_CACHE.get(key)
        if data is not None:
            _IMAGE_CACHE.move_to_end(key)
        return data


def _cache_put_image(key: tuple[str, str, str, int | None], data: bytes) -> None:
    global _IMAGE_CACHE_BYTES
    if len(data) > MAX_IMAGE_CACHE_BYTES // 4:
        return
    with _CACHE_LOCK:
        old = _IMAGE_CACHE.pop(key, None)
        if old is not None:
            _IMAGE_CACHE_BYTES -= len(old)
        _IMAGE_CACHE[key] = data
        _IMAGE_CACHE_BYTES += len(data)
        while _IMAGE_CACHE_BYTES > MAX_IMAGE_CACHE_BYTES and _IMAGE_CACHE:
            _, evicted = _IMAGE_CACHE.popitem(last=False)
            _IMAGE_CACHE_BYTES -= len(evicted)


def _read_json_cached(store: Store, cache: dict[tuple[str, str], dict], cid: str, key: str) -> dict | None:
    ckey = (_store_id(store), cid)
    with _CACHE_LOCK:
        cached = cache.get(ckey)
    if cached is not None:
        return cached
    raw = store.get_or_none(key)
    if raw is None:
        return None
    doc = json.loads(raw)
    with _CACHE_LOCK:
        cache[ckey] = doc
    return doc


def read_manifests(store: Store, keys: list[str]) -> list[dict]:
    """Read manifest.json documents in parallel, caching immutable manifests in memory."""
    sid = _store_id(store)
    results: list[dict] = []
    missing: list[tuple[str, str]] = []
    with _CACHE_LOCK:
        for key in keys:
            cid = key.split("/", 2)[1]
            cached = _MANIFEST_CACHE.get((sid, cid))
            if cached is not None:
                results.append(cached)
            else:
                missing.append((cid, key))
    if not missing:
        return results

    def fetch(item: tuple[str, str]) -> tuple[str, dict | None]:
        cid, key = item
        raw = store.get_or_none(key)
        return cid, (json.loads(raw) if raw is not None else None)

    if len(missing) == 1:
        fetched = [fetch(missing[0])]
    else:
        with ThreadPoolExecutor(max_workers=min(FETCH_WORKERS, len(missing))) as pool:
            fetched = list(pool.map(fetch, missing))

    with _CACHE_LOCK:
        for cid, doc in fetched:
            if doc is not None:
                _MANIFEST_CACHE[(sid, cid)] = doc
                results.append(doc)
    return results


def _resize_jpeg(data: bytes, width: int) -> bytes:
    try:
        img = Image.open(io.BytesIO(data))
        if img.width <= width:
            return data
        img = img.convert("RGB")
        img.thumbnail((width, width), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=76, optimize=True)
        return buf.getvalue()
    except (UnidentifiedImageError, OSError):
        return data


def error(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, "message": message})


def capture_status(store: Store, capture_id: str) -> tuple[str, dict | None]:
    manifest = _read_json_cached(store, _MANIFEST_CACHE, capture_id, f"captures/{capture_id}/manifest.json")
    if manifest is not None:
        return "ready", manifest["frames"]
    if store.keys(f"raw/{capture_id}/"):
        return "processing", None
    return "awaiting_upload", None


def capture_view(store: Store, capture: dict) -> dict:
    status, frames = capture_status(store, capture["capture_id"])
    images = []
    if status == "ready":
        prefix = f"captures/{capture['capture_id']}/images/"
        images = sorted(key.removeprefix(prefix) for key in store.keys(prefix))
    return {
        "capture_id": capture["capture_id"],
        "sku": capture["sku"],
        "kind": capture["kind"],
        "status": status,
        "frames": frames,
        "created_at": capture.get("created_at"),
        "images": images,
    }


@router.post("/captures", status_code=201)
def create_capture(body: CaptureRequest, request: Request, store: StoreDep) -> dict:
    if body.kind not in KINDS:
        raise error(400, "invalid_kind", f'Unknown capture kind "{body.kind}".')
    product = next((p for p in read_catalog(store)["products"] if p["sku"] == body.sku), None)
    if product is None:
        raise error(400, "invalid_sku", f'SKU "{body.sku}" is not in the catalog.')
    if product.get("retired", False):
        raise error(400, "retired_sku", f'SKU "{body.sku}" is retired.')

    capture_id = uuid.uuid4().hex
    capture = {"capture_id": capture_id, "sku": body.sku, "kind": body.kind, "created_at": now()}
    # capture.json must exist before the video upload: on GCS that upload triggers the annotator.
    store.put(f"captures/{capture_id}/capture.json", json.dumps(capture).encode())
    with _CACHE_LOCK:
        _CAPTURE_META[(_store_id(store), capture_id)] = capture

    key = f"raw/{capture_id}/source.webm"
    if store.bucket:
        presigned = store.signed_post(
            key,
            content_type=SOURCE_CONTENT_TYPE,
            min_bytes=MIN_UPLOAD_BYTES,
            max_bytes=MAX_UPLOAD_BYTES,
            expires_in=UPLOAD_EXPIRES_IN,
        )
        upload = {"url": presigned["url"], "fields": presigned["fields"], "expires_in": UPLOAD_EXPIRES_IN}
    else:
        # No bucket to sign against: the browser posts to the local upload route below.
        url = f"{str(request.base_url).rstrip('/')}/captures/{capture_id}/source"
        upload = {"url": url, "fields": {}, "expires_in": UPLOAD_EXPIRES_IN}
    return {"capture_id": capture_id, "upload": upload}


@router.post("/captures/{capture_id}/source", status_code=204)
async def upload_source(
    capture_id: str, file: Annotated[UploadFile, File(...)], store: StoreDep
) -> Response:
    if _read_json_cached(store, _CAPTURE_META, capture_id, f"captures/{capture_id}/capture.json") is None:
        raise error(404, "not_found", "Capture not found.")
    if not (file.content_type or "").startswith("video/webm"):
        raise error(415, "unsupported_media_type", "Upload a WebM video.")
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise error(413, "video_too_large", "Videos must be 100 MB or smaller.")
    if len(data) < MIN_UPLOAD_BYTES:
        raise error(400, "video_too_small", "The video is empty or too small.")
    store.put(f"raw/{capture_id}/source.webm", data)
    return Response(status_code=204)


@router.get("/captures/{capture_id}")
def get_capture(capture_id: str, store: StoreDep) -> dict:
    capture = _read_json_cached(store, _CAPTURE_META, capture_id, f"captures/{capture_id}/capture.json")
    if capture is None:
        raise error(404, "not_found", "Capture not found.")
    return capture_view(store, capture)


@router.get("/captures")
def list_captures(sku: str, store: StoreDep) -> list[dict]:
    # Single bucket listing gives us every capture.json, manifest.json, and image filename at once.
    capture_ids: list[str] = []
    ready_ids: set[str] = set()
    images_by_id: dict[str, list[str]] = {}
    for key in store.keys("captures/"):
        parts = key.split("/", 3)
        if len(parts) < 3:
            continue
        cid = parts[1]
        rest = parts[2]
        if len(parts) == 3 and rest == "capture.json":
            capture_ids.append(cid)
        elif len(parts) == 3 and rest == "manifest.json":
            ready_ids.add(cid)
        elif len(parts) == 4 and rest == "images" and parts[3]:
            images_by_id.setdefault(cid, []).append(parts[3])

    if not capture_ids:
        return []

    sid = _store_id(store)
    metas: dict[str, dict] = {}
    missing_meta: list[str] = []
    with _CACHE_LOCK:
        for cid in capture_ids:
            cached = _CAPTURE_META.get((sid, cid))
            if cached is not None:
                metas[cid] = cached
            else:
                missing_meta.append(cid)

    if missing_meta:
        def fetch_meta(cid: str) -> tuple[str, dict | None]:
            raw = store.get_or_none(f"captures/{cid}/capture.json")
            return cid, (json.loads(raw) if raw is not None else None)

        if len(missing_meta) == 1:
            fetched_meta = [fetch_meta(missing_meta[0])]
        else:
            with ThreadPoolExecutor(max_workers=min(FETCH_WORKERS, len(missing_meta))) as pool:
                fetched_meta = list(pool.map(fetch_meta, missing_meta))

        with _CACHE_LOCK:
            for cid, doc in fetched_meta:
                if doc is not None:
                    _CAPTURE_META[(sid, cid)] = doc
                    metas[cid] = doc

    matched = [metas[cid] for cid in capture_ids if cid in metas and metas[cid]["sku"] == sku]
    if not matched:
        return []

    # Resolve manifests for ready captures and raw-upload presence for pending captures in parallel.
    ready_matched = [c["capture_id"] for c in matched if c["capture_id"] in ready_ids]
    pending_matched = [c["capture_id"] for c in matched if c["capture_id"] not in ready_ids]

    manifests: dict[str, dict] = {}
    missing_manifests: list[str] = []
    with _CACHE_LOCK:
        for cid in ready_matched:
            cached = _MANIFEST_CACHE.get((sid, cid))
            if cached is not None:
                manifests[cid] = cached
            else:
                missing_manifests.append(cid)

    if missing_manifests:
        def fetch_manifest(cid: str) -> tuple[str, dict | None]:
            raw = store.get_or_none(f"captures/{cid}/manifest.json")
            return cid, (json.loads(raw) if raw is not None else None)

        if len(missing_manifests) == 1:
            fetched_manifests = [fetch_manifest(missing_manifests[0])]
        else:
            with ThreadPoolExecutor(max_workers=min(FETCH_WORKERS, len(missing_manifests))) as pool:
                fetched_manifests = list(pool.map(fetch_manifest, missing_manifests))

        with _CACHE_LOCK:
            for cid, doc in fetched_manifests:
                if doc is not None:
                    _MANIFEST_CACHE[(sid, cid)] = doc
                    manifests[cid] = doc

    processing_ids: set[str] = set()
    if pending_matched:
        def has_raw(cid: str) -> tuple[str, bool]:
            return cid, bool(store.keys(f"raw/{cid}/"))

        if len(pending_matched) == 1:
            raw_checks = [has_raw(pending_matched[0])]
        else:
            with ThreadPoolExecutor(max_workers=min(FETCH_WORKERS, len(pending_matched))) as pool:
                raw_checks = list(pool.map(has_raw, pending_matched))
        processing_ids = {cid for cid, exists in raw_checks if exists}

    views: list[dict] = []
    for capture in matched:
        cid = capture["capture_id"]
        if cid in manifests:
            status = "ready"
            frames = manifests[cid]["frames"]
            images = sorted(images_by_id.get(cid, ()))
        elif cid in processing_ids:
            status = "processing"
            frames = None
            images = []
        else:
            status = "awaiting_upload"
            frames = None
            images = []
        views.append(
            {
                "capture_id": cid,
                "sku": capture["sku"],
                "kind": capture["kind"],
                "status": status,
                "frames": frames,
                "created_at": capture.get("created_at"),
                "images": images,
            }
        )
    return views


@router.get("/captures/{capture_id}/images/{name}")
def get_image(
    capture_id: str,
    name: str,
    store: StoreDep,
    w: Annotated[int | None, Query(ge=64, le=1280)] = None,
) -> Response:
    if not CAPTURE_ID_RE.fullmatch(capture_id) or not IMAGE_NAME_RE.fullmatch(name):
        raise error(404, "not_found", "Capture not found.")

    sid = _store_id(store)
    cache_key = (sid, capture_id, name, w)
    cached = _cache_get_image(cache_key)
    if cached is not None:
        return Response(cached, media_type="image/jpeg", headers={"Cache-Control": IMAGE_CACHE_CONTROL})

    full_key = (sid, capture_id, name, None)
    raw = _cache_get_image(full_key)
    if raw is None:
        raw = store.get_or_none(f"captures/{capture_id}/images/{name}")
        if raw is None:
            raise error(404, "not_found", "Image not found.")
        _cache_put_image(full_key, raw)

    data = _resize_jpeg(raw, w) if w is not None else raw
    if w is not None:
        _cache_put_image(cache_key, data)
    return Response(data, media_type="image/jpeg", headers={"Cache-Control": IMAGE_CACHE_CONTROL})


@router.get("/captures/{capture_id}/labels/{name}")
def get_label(capture_id: str, name: str, store: StoreDep, response: Response) -> dict:
    """The annotator's box for frame `name` (e.g. 0000.jpg), YOLO-normalized: cx, cy, w, h in 0..1."""
    if not CAPTURE_ID_RE.fullmatch(capture_id) or not IMAGE_NAME_RE.fullmatch(name):
        raise error(404, "not_found", "Capture not found.")
    raw = store.get_or_none(f"captures/{capture_id}/labels/{name.removesuffix('.jpg')}.txt")
    if raw is None:
        raise error(404, "not_found", "Label not found.")
    cx, cy, w, h = (float(v) for v in raw.decode().split()[1:5])
    response.headers["Cache-Control"] = IMAGE_CACHE_CONTROL  # annotator output never changes
    return {"cx": cx, "cy": cy, "w": w, "h": h}
