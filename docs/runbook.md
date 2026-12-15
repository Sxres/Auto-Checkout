# Runbook

What to check and do when something goes wrong in a running Auto Vision Checkout deployment.

## Who does what

- **Our team (model owner):** we provide Auto Vision Checkout to stores as a service, so we own the model, the cloud VMs, retraining, rollback, and the cloud budget.
- **Our team (on call for the VM):** the same team answers when the recognition VM is down or slow.
- **Store staff at the kiosk:** restart the kiosk page or fix the camera, and contact us when a problem is outside the kiosk.

## Symptoms and actions

| Symptom | First check | Action | Owner |
| --- | --- | --- | --- |
| Wrong charges rise, or low-confidence alert opens after a new model | Retraining page, which version is live and when it was promoted | Promote the previous passed version. The recognition VM swaps within about 60 s. Confirm with `GET /models` that `latest` moved. | Our team (model owner) |
| Kiosk shows the recognizer as unreachable | `infra/vm.sh status` | `infra/vm.sh start`, which waits for `/health`. The VM stops itself after 15 minutes with no product, so this is expected after idle time. | Our team (on call for the VM) |
| `/recognize` returns 503 | VM log for a failed model load | The old model keeps serving if a swap fails. If none loaded, check `models/latest.json` and that its weights exist in the bucket. | Our team (model owner) |
| Retrain shows as failed or lost | `GET /retrain` log; `gcloud compute instances get-serial-port-output avc-gpu` | An L4 stockout returns "no GPU available". Retry in a few minutes. The VM stops itself after 90 minutes. | Our team (model owner) |
| Camera disconnected alert | Kiosk browser camera permission | Reload the kiosk page on localhost or HTTPS and allow the camera | Store staff at the kiosk |
| Budget alert at 50%, 90%, or 100% | `infra/vm.sh status` for any running VM | `infra/vm.sh stop`, then check the training VM is `TERMINATED` | Our team (model owner) |

## Rollback

1. Open the Retraining page in the manager console.
2. Pick the last version that passed the swipe gate and promote it.
3. Watch `GET /models` until `latest` shows that version, then swipe one product at the kiosk.

The recognition VM polls `models/latest.json` and hot-swaps the new weights without a restart.

## Rollback test

Not recorded yet. Record the date, the version rolled back from and to, and the seconds from clicking promote to the first `/recognize` reply from the older model.
