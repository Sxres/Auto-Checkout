# Load Test Report

Load tests of the **Recognition VM** (`avc-recognize`) and **Cloud Run Capture API** (`avc-api`), run on **2026-12-09** with Locust 2.48.

Two runs are compared:
- **Run 1 (baseline, before PR #36):** PyTorch inference on CPU, synchronous 5 fps kiosk client (`KioskUser`).
- **Run 2 (after PR #36):** OpenVINO inference on CPU (`AVC_OPENVINO=1`, model `20261209T223006Z`, metrics publishing removed in PR #37), 15 fps streaming kiosk client (`StreamKioskUser`) with server-side stale-frame skipping.

---

## Summary

- **Pass criterion (p95 <= 500 ms, 0% errors at 2 kiosks):** Both runs pass; Run 2 cuts 2-kiosk p95 latency roughly in half (**63 ms** vs **130 ms**) while serving **3x the frame rate** (30 fps vs 10 fps).
- **Recognition VM capacity:** One `c3-standard-8` CPU VM now processes **~58 frames/s** (3.5x Run 1's ~16.6 frames/s), serving **4 kiosks at the full 15 fps**. Past 4 kiosks, the server skips stale frames (`skipped: true`), keeping p95 <= 130 ms at 8 kiosks (down from 490 ms in Run 1) at the cost of fewer voted frames per kiosk (~9.6 fps at 6 kiosks, ~6.7 fps at 8 kiosks).
- **Cloud Run API:** Zero errors across 3,074 requests (Run 2) and 3,379 requests (Run 1) under a 50-user burst. Warm Run 2 performance improved to **380 ms p50 / 650 ms p95** (vs 400 ms / 2.0 s in Run 1), though cold-start spikes on the freshly deployed revision (`avc-api-00015-b8r`) pushed overall p95 to 3.5 s.

---

## Test Setup

| Component | Configuration |
| --- | --- |
| **Recognition VM** | `avc-recognize` (`c3-standard-8`, `us-central1-a`, CPU only, single instance, no autoscaling) serving `POST /recognize` on `:8000` |
| **Capture API** | Cloud Run `avc-api` (1 CPU, 1 GiB, max 3 instances) serving `GET /health`, `/metrics/summary`, `/review`, `/overview`, `/products` |
| **Client** | Locust 2.48 running on a laptop (all latencies include laptop -> `us-central1` network round trip) |
| **Test frames** | 18 real product frames (640 px JPEG, quality 85), cut from swipe clips |
| **Kiosk step-up** | `ml/scripts/kiosk_shape.py`: `1 -> 2 -> 4 -> 6 -> 8` kiosks, 2 min per step (10 min total) |
| **API burst** | `ManagerUser` in `ml/scripts/locustfile.py`: 50 users, 5/s ramp, 3 min, 1–3 s wait between reads |

### Kiosk Traffic Models (`ml/scripts/locustfile.py`)

- **Run 1 (`KioskUser`):** Sends 1 frame every 200 ms (`5 fps`) and waits for the response before sending the next frame.
- **Run 2 (`StreamKioskUser`):** Sends 1 frame every 67 ms (`15 fps`) with `stream` (UUID per kiosk) and `t` (capture timestamp in ms), allowing up to **3 requests in flight**.
  - If 3 requests are already in flight, the client drops the frame (`KIOSK dropped (3 in flight)`).
  - If a newer frame for the same `stream` is already waiting on the server, `/recognize` returns `skipped: true` without running inference (`/recognize (skipped: newer frame waiting)`).

Writes (`/captures`, `/review` POST, `/checkouts`, `/retrain`) were not tested.

---

## Recognition VM Results (`POST /recognize`)

### Run 2: 15 fps Streaming + OpenVINO (`runs/load/kiosk15_stats.csv`)

- **Total Locust events:** 37,642 (0 failures)
  - **Processed:** 25,725 (avg 85.3 ms, p50 84 ms, p95 120 ms, p99 130 ms, max 978 ms)
  - **Skipped (newer frame waiting):** 11,833 (p50 110 ms, p95 130 ms, p99 190 ms)
  - **Client-dropped (3 in flight):** 84 (~0.2%)

Per-step breakdown (rates exclude the first 20 s of each step; latencies are medians of rolling percentiles excluding the first 30 s of each step):

| Kiosks | Frames/s sent | Processed/s | Skipped/s | Processed/kiosk | p50 | p95 | p99 | Run 1 p95 (5 fps, PyTorch) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 15 | 14.8 | 0.0 | 14.8 | 45 ms | 46 ms | 48 ms | 81 ms |
| 2 | 30 | 29.1 | 0.0 | 14.6 | 59 ms | 63 ms | 68 ms | 130 ms |
| 4 | 60 | 59.4 | 0.4 | 14.9 | 81 ms | 110 ms | 120 ms | 240 ms |
| 6 | 90 | 57.7 | 32.6 | 9.6 | 110 ms | 120 ms | 130 ms | 370 ms |
| 8 | 120 | 53.4 | 65.6 | 6.7 | 110 ms | 130 ms | 190 ms | 490 ms |

### Run 1: 5 fps Synchronous + PyTorch (`runs/load/kiosk_stats.csv`)

- **Total requests:** 7,779 (0 failures; overall avg 300.2 ms, p50 350 ms, p95 490 ms, p99 500 ms, max 703 ms).
- Per-step breakdown (first 20 s of each step excluded):

| Kiosks | Frames/s asked | Frames/s served | p50 | p95 | p99 |
| --- | --- | --- | --- | --- | --- |
| 1 | 5 | 5.0 | 80 ms | 81 ms | 81 ms |
| 2 | 10 | 10.0 | 110 ms | 130 ms | 130 ms |
| 4 | 20 | 16.7 | 240 ms | 240 ms | 250 ms |
| 6 | 30 | 16.6 | 360 ms | 370 ms | 370 ms |
| 8 | 40 | 16.5 | 490 ms | 490 ms | 500 ms |

### Key Takeaways (Recognition VM)

1. **Throughput:** OpenVINO increased single-VM capacity from **~16.6 frames/s** to **~58 frames/s** (3.5x).
2. **Kiosks per VM:** One VM handles **4 kiosks at full 15 fps** (vs 3 kiosks at 5 fps in Run 1). The 2-kiosk demo setup has large headroom (p95 63 ms).
3. **Graceful overload:** In Run 1, requests queued behind the single predictor lock and latency climbed linearly with kiosk count (up to 490 ms p95 at 8 kiosks). In Run 2, stale-frame skipping keeps p95 <= 130 ms even at 8 kiosks, trading frame rate per kiosk (9.6 fps at 6 kiosks, 6.7 fps at 8 kiosks) for bounded latency.

---

## Cloud Run Capture API Results (50 Users, 3 Min)

### Run 2: Revision `avc-api-00015-b8r` (`runs/load/api2_stats.csv`)

- **Total requests:** 3,074 (0 failures, ~17.1 req/s overall).

| Endpoint | Requests | p50 | p95 | p99 | Max |
| --- | --- | --- | --- | --- | --- |
| `/health` | 347 | 42 ms | 480 ms | 5.3 s | 10.7 s |
| `/metrics/summary` | 340 | 42 ms | 380 ms | 1.1 s | 5.7 s |
| `/review` | 635 | 150 ms | 1.9 s | 12.0 s | 31.2 s |
| `/overview` | 1,037 | 460 ms | 4.8 s | 8.5 s | 31.4 s |
| `/products` | 715 | 560 ms | 5.8 s | 16.0 s | 35.1 s |
| **All** | **3,074** | **420 ms** | **3.5 s** | **8.9 s** | **35.1 s** |
| All, cold (first 40 s) | — | 2.0 s | 7.8 s | — | — |
| All, warm (100 s to end) | — | 380 ms | 650 ms | — | — |

### Run 1: Baseline (`runs/load/api_stats.csv`)

- **Total requests:** 3,379 (0 failures, ~18.9 req/s overall, ~21 req/s warm).

| Endpoint | Requests | p50 | p95 | p99 | Max |
| --- | --- | --- | --- | --- | --- |
| `/health` | 387 | 44 ms | 290 ms | 850 ms | 3.9 s |
| `/metrics/summary` | 354 | 45 ms | 320 ms | 630 ms | 12.3 s |
| `/review` | 773 | 140 ms | 860 ms | 3.8 s | 22.3 s |
| `/overview` | 1,129 | 430 ms | 1.6 s | 4.1 s | 23.3 s |
| `/products` | 736 | 570 ms | 4.1 s | 7.8 s | 28.9 s |
| **All** | **3,379** | **390 ms** | **1.6 s** | **6.1 s** | **28.9 s** |

### Key Takeaways (Capture API)

- **Warm vs cold:** Run 2 started cold on a newly deployed revision (`cold p50 2.0 s` vs Run 1's `760 ms`), which inflated the whole-run p95. Once warm (100 s onward), Run 2 was substantially faster (**p95 650 ms** vs **2.0 s** in Run 1).
- **Slowest endpoints:** `/products` (reads `catalog.json` from GCS and runs `_derive(store)` per request) and `/overview` remain the slowest endpoints.

---

## Caveats

- **Accuracy below 11 fps is unmeasured:** The swipe gate was measured at 11 fps and 15 fps (`VOTE_TO_ADD = 2.0`). Above 4 kiosks per VM, each kiosk receives 6.7–9.6 processed fps, whose swipe accuracy has not been measured.
- **Single-laptop vantage point:** All timings include the test laptop's network latency to `us-central1`.
- **Single VM, no autoscaling:** `avc-recognize` is a single instance that idle-stops after 15 minutes without a detected product.

---

## Artifacts & How to Rerun

Raw Locust reports (HTML, CSVs, logs) are stored locally under `runs/load/` (untracked in git):
- **Run 1:** `kiosk.html`, `kiosk_stats.csv`, `kiosk_stats_history.csv`, `api.html`, `api_stats.csv`, `api_stats_history.csv`
- **Run 2:** `kiosk15.html`, `kiosk15_stats.csv`, `kiosk15_stats_history.csv`, `kiosk15.log`, `api2.html`, `api2_stats.csv`, `api2_stats_history.csv`, `api2.log`

To rerun (set `LOAD_FRAMES` to a directory of 640-px real-product JPEGs so the VM idle timer stays alive, and ensure the VM is started via `PROJECT=<project_id> infra/vm.sh start`):

```bash
LOAD_FRAMES=<frames dir> uvx locust -f ml/scripts/locustfile.py,ml/scripts/kiosk_shape.py StreamKioskUser --headless \
  --host http://<recognize_ip>:8000 --html runs/load/kiosk15.html --csv runs/load/kiosk15 --csv-full-history

uvx locust -f ml/scripts/locustfile.py ManagerUser --headless -u 50 -r 5 -t 3m \
  --host <api_url> --html runs/load/api2.html --csv runs/load/api2 --csv-full-history
```
