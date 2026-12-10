import contextlib
import io
import logging
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from PIL import Image, UnidentifiedImageError
from starlette.concurrency import run_in_threadpool

from . import streams
from .captures import router as captures_router
from .catalog import product_for
from .inference import (
    ModelUnavailable,
    Predictor,
    get_predictor,
    model_loaded,
    start_model_watcher,
    stop_model_watcher,
)
from .monitoring import router as monitoring_router
from .overview import router as overview_router
from .products import router as products_router
from .review import router as review_router
from .schemas import Detection, ImageSize, Item, RecognizeResponse
from .storage import get_store
from .telemetry import SNAPSHOT_KEY, SnapshotPublisher, publish_enabled, telemetry
from .training import router as training_router

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI):
    await run_in_threadpool(start_model_watcher)
    publisher = None
    if publish_enabled():  # the recognition VM shares its telemetry with the always-on API (#27)
        store = get_store()
        publisher = SnapshotPublisher(lambda data: store.put(SNAPSHOT_KEY, data), model_loaded)
        publisher.start()
    try:
        yield
    finally:
        if publisher is not None:
            publisher.stop()
        stop_model_watcher()


app = FastAPI(title="Auto Vision Checkout API", lifespan=lifespan)

DEFAULT_ORIGINS = "http://localhost:5173,http://127.0.0.1:5173"

app.add_middleware(
    CORSMiddleware,
    allow_origins=os.environ.get("AVC_CORS_ORIGINS", DEFAULT_ORIGINS).split(","),
    allow_methods=["*"],
    allow_headers=["*"],
)

# Probes and the metrics read itself would only dilute the numbers they report.
UNTRACKED_PATHS = {"/health", "/metrics/summary"}


@app.middleware("http")
async def track_requests(request: Request, call_next):
    if request.method == "OPTIONS" or request.url.path in UNTRACKED_PATHS:
        return await call_next(request)
    started = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        telemetry.record_request((time.perf_counter() - started) * 1000, error=True)
        raise
    telemetry.record_request((time.perf_counter() - started) * 1000, error=response.status_code >= 500)
    return response


app.include_router(captures_router)
app.include_router(monitoring_router)
app.include_router(overview_router)
app.include_router(products_router)
app.include_router(review_router)
app.include_router(training_router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


def require_predictor() -> Predictor:
    try:
        return get_predictor()
    except ModelUnavailable as exc:
        raise HTTPException(
            status_code=503,
            detail={"code": "model_unavailable", "message": str(exc)},
        ) from exc


def mark_activity() -> None:
    # The recognition VM's idle stop counts minutes since this file last changed (#28): an open
    # kiosk tab keeps the CPU busy, so CPU load can't tell a forgotten kiosk from a working one.
    path = os.environ.get("AVC_ACTIVITY_FILE")
    if path:
        with contextlib.suppress(OSError):
            Path(path).touch()


def error(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, "message": message})


@app.post("/recognize", response_model=RecognizeResponse)
async def recognize(
    file: Annotated[UploadFile, File(...)],
    predictor: Annotated[Predictor, Depends(require_predictor)],
    stream: Annotated[str | None, Form(max_length=64)] = None,  # the kiosk's stream id
    t: Annotated[float | None, Form()] = None,  # the frame's capture time on the kiosk, ms
) -> RecognizeResponse:
    if not (file.content_type or "").startswith("image/"):
        raise error(415, "unsupported_media_type", "Upload a JPEG or PNG image.")

    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise error(413, "image_too_large", "Images must be 10 MB or smaller.")

    try:
        image = Image.open(io.BytesIO(data))
        image.load()
    except (UnidentifiedImageError, OSError) as exc:
        raise error(400, "invalid_image", "The upload could not be decoded as an image.") from exc

    image = image.convert("RGB")
    width, height = image.size
    size = ImageSize(width=width, height=height)

    def timed_predict():
        started = time.perf_counter()
        result = predictor.predict(image)
        telemetry.record_inference((time.perf_counter() - started) * 1000)
        return result

    streamed = stream is not None and t is not None
    if streamed:
        streams.arrive(stream, t)
        raw_detections = await run_in_threadpool(streams.run_latest, stream, t, timed_predict)
        if raw_detections is None:
            return RecognizeResponse(items=[], detections=[], image=size, skipped=True)
    else:
        raw_detections = await run_in_threadpool(timed_predict)

    detections: list[Detection] = []
    for raw in raw_detections:
        product = product_for(raw.class_id)
        if product is None:
            continue
        x1, y1, x2, y2 = raw.box
        detections.append(
            Detection(
                label=product["name"],
                sku=product["sku"],
                class_id=raw.class_id,
                confidence=round(raw.confidence, 4),
                x=round(x1 / width * 100, 2),
                y=round(y1 / height * 100, 2),
                w=round((x2 - x1) / width * 100, 2),
                h=round((y2 - y1) / height * 100, 2),
            )
        )
    detections.sort(key=lambda d: d.confidence, reverse=True)
    telemetry.record_scan(detections[0].confidence if detections else None)
    if detections:
        mark_activity()

    items: list[Item] = []
    seen: set[str] = set()
    for detection in detections:
        if detection.sku in seen:
            continue
        seen.add(detection.sku)
        product = product_for(detection.class_id)
        items.append(
            Item(
                key=product["sku"],
                sku=product["sku"],
                name=product["name"],
                price=product["price"],
                art=product["art"],
            )
        )

    response = RecognizeResponse(items=items, detections=detections, image=size)
    if streamed:
        top = (detections[0].sku, detections[0].confidence) if detections else None
        verdict = streams.vote(stream, t, top, items[0] if items else None)
        response.add, response.charge, response.review = verdict.add, verdict.charge, verdict.review
    return response