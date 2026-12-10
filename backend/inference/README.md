# Inference and recognition contract

Model loading and prediction live in `backend/app/inference.py`; the catalog, pricing, and
response shaping live in `backend/app/main.py`. The trained detector is **YOLO11s** (`imgsz=640`),
fine-tuned in #6 on the four starter products.

`ultralytics` is imported lazily inside `YoloPredictor`, so the API and its tests run without the
`ml` dependency group. When the weights or the ML runtime are missing, `/recognize` returns `503`
rather than failing at import time.

## Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `AVC_MODEL_PATH` | `ml/model/best.pt` | Local `.pt` checkpoint, or a pointer JSON (`gs://<bucket>/models/latest.json` or local `models/latest.json`) |
| `AVC_STORE` | _(unset; repo `catalog.json`)_ | Store root (`gs://<bucket>` or local dir) whose `catalog.json` maps class IDs to names/prices (#20) |
| `AVC_CONF_THRESHOLD` | `0.35` | Minimum detection confidence |
| `AVC_MODEL_POLL_SECONDS` | `60` | Poll interval when `AVC_MODEL_PATH` points to `latest.json` |
| `AVC_MODEL_CACHE_DIR` | `<tmp>/avc-models` | Local disk directory for weights downloaded from `latest.json` |
| `AVC_CORS_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | Comma-separated allowed kiosk origins |
| `AVC_PUBLISH_METRICS` | _(unset)_ | `1`: publish telemetry to `monitoring/recognizer.json` every 30 s (#27). Off on the recognition VM: its service account is read-only |
| `AVC_LOW_CONFIDENCE` | `0.6` | A product scan whose best box scores below this counts as low-confidence |
| `AVC_ALERT_API_P95_MS` | `1000` | Alert when API p95 latency exceeds this |
| `AVC_ALERT_ERROR_RATE_PCT` | `5` | Alert when the API 5xx rate exceeds this |
| `AVC_ALERT_MODEL_P95_MS` | `500` | Alert when model inference p95 exceeds this |
| `AVC_ALERT_LOW_CONFIDENCE_PCT` | `25` | Alert when the low-confidence scan rate exceeds this |

The checkpoint is git-ignored (`*.pt`). For local runs, get `best.pt` from the team Google Drive
and place it at `ml/model/best.pt`, or point `AVC_MODEL_PATH` elsewhere. Install the runtime with
`uv sync --group ml`.

The checkpoint is loaded and warmed up with one dummy inference during application startup, so
the first customer scan is fast. Loading plus CUDA warmup takes roughly 50s on an RTX 4060;
without it the first scan would block for that long. If the weights or runtime are missing,
startup logs a warning and `/recognize` returns `503` — the service still boots and `/health`
still passes.

### Promoted model hot-swap (`latest.json`, issue #21)

When `AVC_MODEL_PATH` points to a JSON pointer such as `gs://<bucket>/models/latest.json`
(`{"version", "weights", "dataset"}`):

1. At startup, the service downloads the weights named by `weights`, loads them, warms up the
   detector with a dummy 640×640 frame, and loads `catalog.json` from `AVC_STORE`.
2. A background daemon thread polls `latest.json` every `AVC_MODEL_POLL_SECONDS` (default 60 s).
3. Whenever `version` changes, the thread downloads, loads, and warms up the new model and reloads
   `catalog.json` **off the request path**, then swaps the predictor reference atomically — live
   `/recognize` scans never block or fail during the swap.
4. If reading `latest.json`, downloading weights, loading, or warming up fails, the error is logged
   and the current model keeps serving.

Publish the starter 4-product `ml/model/best.pt` (`--force` bypasses the swipe-clip gate) with:

```bash
uv run python ml/scripts/publish_model.py ml/model/best.pt gs://<bucket> --force
```

Retrains do this on their own: "Start training" in the console (`POST /retrain`) runs
[`ml/scripts/retrain.py`](../../ml/scripts/retrain.py) in the box's container, which trains, gates
and publishes (see `ml/README.md`, #16). To gate and publish a checkpoint by hand, run the swipe gate
first and pass `--gate gate.json` (`publish_model.py` refuses to promote weights without a passing
gate matching their SHA-256):

```bash
python ml/scripts/gate.py gs://<bucket> /tmp/ds-<version> runs/detect/retrain/weights/best.pt
python ml/scripts/publish_model.py runs/detect/retrain/weights/best.pt gs://<bucket> \
  --gate runs/detect/retrain/gate.json --dataset <version>
```

## Cloud recognition VM (issues #21 and #28)

Recognition runs in Docker on a Compute Engine `c3-standard-8`, CPU only (`us-central1`, static
external IP, port `8000` restricted to `allowed_cidrs`); retrains run on a separate L4 VM. Manage it
with [`infra/vm.sh`](../../infra/vm.sh):

```bash
infra/vm.sh push      # build infra/gpu.Dockerfile and push to Artifact Registry
infra/vm.sh start     # start the VM, wait for /health, and print http://<recognize_ip>:8000
infra/vm.sh status    # inspect VM status, static URL, and /health
infra/vm.sh stop      # stop the VM
```

Point the kiosk laptop's `frontend/.env` at the VM while keeping `VITE_CAPTURE_API_URL` on the
Cloud Run capture API:

```bash
VITE_API_URL=http://<recognize_ip>:8000
VITE_CAPTURE_API_URL=<api_url output>
```

**Idle stop:** A cron job on the VM checks every minute when `/recognize` last found a product
and stops the instance automatically after 15 minutes without one (an open kiosk tab showing an empty counter does not keep it up). Running
`infra/vm.sh start` brings it back on the same static URL with whatever `models/latest.json`
currently names. See [`infra/README.md`](../../infra/README.md) for IAM, firewall, and Terraform
details.

### Latency and throughput (kiosk laptop)

| Target | Time per `/recognize` | Time to charge (enter view → basket) | Sustained req/s | Notes |
| --- | --- | --- | --- | --- |
| Local RTX 4060 (laptop) | ~90 ms (incl. frame + HTTP) | ~200 ms (`VOTE_TO_ADD=1.5`) | ~11 req/s | Measured in #8 (`POLL_MS=80`, 640px edge) |
| Compute Engine L4 (`us-central1-c`) | ~240 ms (cold single-shot; ~26 ms RTT) | _not measured_ | _not measured_ | #21 box, replaced by the CPU VM in #28 |
| Compute Engine `c3-standard-8` CPU (`us-central1-a`) | 130 ms p50, 149 ms p90 (50 sequential requests, ~50 ms RTT) | ~300–400 ms estimated (2–3 frames to reach the 1.5 vote) | ~7.5 req/s | #28, 640×360 JPEG from a laptop; a new connection per request |
| `c3-standard-8` CPU, inference only (Xeon 8481C) | torch 50 ms; OpenVINO 16 ms p50, 17 ms p90 | — | torch 17, OpenVINO 62 frames/s (2 threads, one lock) | 2026-12-09, model 20261209T223006Z, 49 swipe frames; enough for 4 kiosks at 15 fps |
| Laptop CPU, OpenVINO (`AVC_OPENVINO=1`) | 30 ms p50, 38 ms p90 (local, 15 fps stream, ≤3 in flight) | — | ~33 req/s | 70 swipe clips replayed: 63 right / 5 wrong / 2 rescan; torch on the same CPU: 47 ms a frame |

## Monitoring (issue #27)

Every API process keeps an in-memory 15-minute rolling window (`backend/app/telemetry.py`): request
latency and 5xx rate (middleware; `/health` and `/metrics/summary` are not counted), model inference
time, and the low-confidence scan rate (scans with no detections are the kiosk idling and are skipped).
`GET /metrics/summary` returns that window; `/health` is unchanged and touches nothing.

The recognition VM's `:8000` is firewalled to `allowed_cidrs`, so Cloud Run cannot poll it. Instead the
VM can write its summary to `monitoring/recognizer.json` in the bucket every 30 s (`AVC_PUBLISH_METRICS=1`)
for the capture API to read; a snapshot older than 90 s means the recognizer is offline. It is off on the
VM: the `avc-recognize` service account only reads the bucket (`infra/main.tf`), so writes failed with 403.

| Endpoint | Purpose |
| --- | --- |
| `GET /monitoring` | Kiosk, API, model and alerts for the console; also evaluates the alert rules |
| `GET /kiosks` | Kiosks by last heartbeat; online = seen within 90 s |
| `POST /kiosks/{id}/heartbeat` | `{"camera_connected": bool, "name": str}`; the kiosk sends it every 30 s and on camera changes |
| `POST /kiosks/{id}/failures` | `{"reason": str}`; one per kiosk failure episode, counted over 24 h |
| `POST /alerts/{id}/resolve` | Marks an alert resolved (persisted in `monitoring/alerts.json`) |

Alert rules: API p95 latency, API error rate, model p95 latency, low-confidence rate (each needs 20
samples in the window), camera disconnected while the kiosk is online, and recognizer unreachable
while a kiosk is online (the VM idle-stops by design, so it only alerts when someone is at the kiosk).
A breached rule opens one alert and resolves it when the rule clears. Resolving an alert by hand
silences that rule until it clears once, so a still-breached threshold does not reopen it right away.
Resolved alerts are kept 24 hours.

## Catalog

`backend/app/catalog.json` is the single source of truth mapping model class IDs to SKU, name,
price, and UI art. The dataset build (`ml/scripts/dataset.py`) writes these class IDs into the
training labels, so the checkpoint's `names` are the SKUs. A new product gets the next unused
class ID; never reuse or reorder them.

| Class ID | Class | SKU | Name | Price (USD) |
| --- | --- | --- | --- | --- |
| 0 | `coca_cola` | `COKE-330` | Coca-Cola 330ml | 1.99 |
| 1 | `ketchup` | `HEINZ-570` | Heinz Ketchup 570g | 3.49 |
| 2 | `ice_cream` | `BJ-473` | Ben & Jerry's 473ml | 5.99 |
| 3 | `nutella` | `NUT-750` | Nutella 750g | 6.49 |

Prices are `per_item` in USD. The frontend never duplicates this mapping; it reads names, prices,
and art from API responses.

## `POST /recognize`

`multipart/form-data` with a single field **`file`** containing a JPEG or PNG, max 10 MB.

### Units

- **`confidence`** is a probability in **0–1**.
- **`x`, `y`, `w`, `h`** are **percentages (0–100) of the uploaded image**, origin top-left.
  `x`/`y` are the box's top-left corner; `w`/`h` its extent. They are relative to the image you
  uploaded, not to any display area.
- **`image`** echoes the decoded pixel dimensions, so a client can convert to absolute pixels.

The kiosk uploads the whole camera frame and sizes its preview card to that frame's aspect ratio,
so the frame fills the card with no letterboxing, cropping, or distortion. These percentages
therefore map directly onto the card.

### Recognized product — `200`

```json
{
  "items": [
    { "key": "COKE-330", "sku": "COKE-330", "name": "Coca-Cola 330ml", "price": 1.99, "art": "can" }
  ],
  "detections": [
    { "label": "Coca-Cola 330ml", "sku": "COKE-330", "class_id": 0, "confidence": 0.93,
      "x": 12.5, "y": 20.0, "w": 18.2, "h": 30.1 }
  ],
  "image": { "width": 1280, "height": 720 }
}
```

`detections` and `items` are ordered by descending confidence. `items` is deduplicated by SKU.

### No detections — `200`

A valid image containing nothing recognizable is a success, not an error:

```json
{ "items": [], "detections": [], "image": { "width": 1280, "height": 720 } }
```

### Errors

All errors use `{"detail": {"code": "...", "message": "..."}}`.

| Status | `code` | Cause |
| --- | --- | --- |
| 400 | `invalid_image` | Bytes could not be decoded as an image |
| 413 | `image_too_large` | Upload exceeds 10 MB |
| 415 | `unsupported_media_type` | `Content-Type` is not `image/*` |
| 503 | `model_unavailable` | Weights missing/unreadable, or `ml` group not installed |

```json
{ "detail": { "code": "model_unavailable", "message": "Model weights not found at ml/model/best.pt. Set AVC_MODEL_PATH to a valid checkpoint." } }
```

## Swipe recognition

The kiosk recognizes continuously — there is no scan button. While the camera is live and no modal
is open it captures a frame every 67 ms (15 fps) and sends it with its stream id (new per basket) and
capture time, with up to 3 requests in flight. Replies can return out of order: the kiosk shows only
the newest frame's boxes. At 5 fps a quick swipe left too few frames for the vote: the original four
products got 9 of 20 swipe clips right at 5 fps and 17 at 11–15 fps.

The vote runs on the server, per stream (`backend/app/streams.py`, rule in `ml/scripts/swipe.py`, which
the retrain gate also uses). Frames vote in capture order; a frame whose stream already has a newer
frame waiting is skipped before inference (`skipped: true`), so a slow box drops frames instead of
falling behind. The reply carries `add` (the charged item, repeated until it leaves the frame) and
`charge` (the stream's charge count; the kiosk adds once per new count, so a lost reply can't lose a
charge), plus `review` when the frame is worth sending to the review queue. A request without
`stream` and `t` gets none of this, and the kiosk falls back to voting itself against such a server.

Frames are capped at **640px** on the long edge. YOLO letterboxes to `imgsz=640` regardless, so a
larger upload is discarded server-side while costing encode time, bandwidth, and decode. Measured
on the four held-out products, 640 vs 1280 gave the same SKU every time, confidence within ±0.01,
and boxes within ~2 percentage points, at roughly a third of the bytes (~25 KB vs ~100 KB).

Each frame's top detection adds its confidence to that SKU, and once a SKU's total reaches **2.0**
it is added to the basket. Scanning the same SKU again increments its quantity. Measured time from an item
entering view to being charged: ~200ms.

After an item is charged, further detections are ignored until the frame has been empty for
**450ms** — i.e. the item has left view. That re-arms the kiosk for the next swipe and stops one
item being charged repeatedly while it sits in frame. This guard is deliberately **time-based, not
frame-count-based**: a frame count would shrink as the poll rate rose, letting a brief detection
dropout re-arm and charge the same item twice. An empty frame never changes the basket.

Tunable constants: `VOTE_TO_ADD` and `REARM_EMPTY_MS` in `ml/scripts/swipe.py` (mirrored in the kiosk's
fallback vote in `frontend/src/lib/state.svelte.js`), `FRAME_MS` and `MAX_CAPTURE_EDGE` in `Kiosk.svelte`. Raising `VOTE_TO_ADD` demands more agreeing
frames — slower, but fewer wrong charges given the known Coca-Cola/ketchup confusion.

## Running a local request

```bash
uv sync --group ml
uv run uvicorn app.main:app --reload --app-dir backend --port 8000

curl -s -X POST http://localhost:8000/recognize \
  -F "file=@ml/data/fooddata/coca cola/IMG_0001.HEIC" # use a JPEG/PNG frame
```

Convert a capture to JPEG first if needed; HEIC is not accepted by this endpoint.

## Tests

`backend/tests/test_recognize.py` overrides the `require_predictor` dependency with a fake, so CI
(`uv sync --frozen`, no `ml` group) needs neither a GPU nor a model download.

## Known limitations

- The kiosk uploads the full camera frame, so a portrait viewport no longer changes what the model
  sees. A camera that itself delivers a portrait frame is still off-distribution, since training
  images are 1280x720 landscape.
- The model confuses Coca-Cola with ketchup in roughly 10% of swipes (see `ml/README.md`).
  Raise `AVC_CONF_THRESHOLD` to trade recall for fewer wrong charges.