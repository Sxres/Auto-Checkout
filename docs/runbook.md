# Runbook

What to check and do when something goes wrong in a running Auto Vision Checkout deployment.

## Who does what

- **Gregorius Reynard Lin (model owner):** we provide Auto Vision Checkout to stores as a service, so the model owner owns the model, the cloud VMs, retraining, rollback, and the cloud budget.
- **Our team (on call for the VM):** the same team answers when the recognition VM is down or slow.
- **Store staff at the kiosk:** restart the kiosk page or fix the camera, and contact us when a problem is outside the kiosk.

## Symptoms and actions

| Symptom | First check | Action | Owner |
| --- | --- | --- | --- |
| Wrong charges rise, or low-confidence alert opens after a new model | Retraining page, which version is live and when it was promoted | Promote the previous passed version. The recognition VM swaps within about 60 s. Confirm with `GET /models` that `latest` moved. | Gregorius Reynard Lin (model owner) |
| Kiosk shows the recognizer as unreachable | `infra/vm.sh status` | `infra/vm.sh start`, which waits for `/health`. The VM stops itself after 15 minutes with no product, so this is expected after idle time. | Our team (on call for the VM) |
| `/recognize` returns 503 | VM log for a failed model load | The old model keeps serving if a swap fails. If none loaded, check `models/latest.json` and that its weights exist in the bucket. | Gregorius Reynard Lin (model owner) |
| Retrain shows as failed or lost | `GET /retrain` log; `gcloud compute instances get-serial-port-output avc-gpu` | An L4 stockout returns "no GPU available". Retry in a few minutes. The VM stops itself after 180 minutes. | Gregorius Reynard Lin (model owner) |
| Camera disconnected alert | Kiosk browser camera permission | Reload the kiosk page on localhost or HTTPS and allow the camera | Store staff at the kiosk |
| Budget alert at 50%, 90%, or 100% | `infra/vm.sh status` for any running VM | `infra/vm.sh stop`, then check the training VM is `TERMINATED` | Gregorius Reynard Lin (model owner) |

## Rollback

1. Open the Retraining page in the manager console.
2. Pick the last version that passed the swipe gate and promote it.
3. Watch `GET /models` until `latest` shows that version, then swipe one product at the kiosk.

The recognition VM polls `models/latest.json` and hot-swaps the new weights without a restart.

## Rollback test

- **Date:** 2026-12-14 (local Docker backend in pointer mode with OpenVINO on CPU and the default 60 s poll interval, `AVC_MODEL_POLL_SECONDS=60`).
- **Rollback (`20261211T005348Z` → `20261209T223006Z`):** **43.9 s** from `POST /models/20261209T223006Z/promote` (47 ms HTTP reply, `GET /models` updated immediately) to the first `/recognize` reply served by `20261209T223006Z` (OpenVINO export took 2.7 s; container `RestartCount=0`).
- **Restore (`20261209T223006Z` → `20261211T005348Z`):** **53.9 s** from `POST /models/20261211T005348Z/promote` (63 ms HTTP reply) to the first `/recognize` reply recognizing `PRD-017` (`Coca Cola Zero Sugar 355ml`, confidence `0.8758`) again.
