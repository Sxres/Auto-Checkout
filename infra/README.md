# Infrastructure

## Local

The Dockerfiles build the local backend and kiosk frontend. From the repository root:

```bash
docker compose up --build
```

- `backend.Dockerfile` — the FastAPI app (uvicorn on :8000).
- `frontend.Dockerfile` — the Svelte kiosk built and served by nginx on :80.

## GCP stack (issues #14, #21 and #28)

[`main.tf`](main.tf) is a Terraform stack deployed to `us-central1`. It runs the capture API and
the #12 annotator on Cloud Run, a CPU recognition VM that serves `/recognize`, and an L4 training
VM that runs only during a retrain (#16, #28). GCP has no SAM equivalent — Terraform is the
infrastructure-as-code layer, [`deploy.sh`](deploy.sh) builds/pushes the Cloud Run images and
applies the stack, and [`vm.sh`](vm.sh) builds the VM image and manages the recognition VM.

The project's GPU quota is 1 (`GPUS_ALL_REGIONS`), so recognition runs on CPU: YOLO11s on a
`c3-standard-8` measured about 20 fps (50 ms a frame, JPEG decode included) on 2026-12-03, and one
kiosk needs 11–15. Training no longer shares a machine with the kiosk.

| Resource | What it is |
| --- | --- |
| `google_storage_bucket.capture` | One GCS bucket for `raw/`, `captures/`, `datasets/`, `models/`. Uniform access, public access prevented; CORS allows POST from the console origins. `prevent_destroy`, so teardown never deletes captures or models. |
| `google_cloud_run_v2_service.api` | The FastAPI app on Cloud Run (`api.Dockerfile`, default dependencies only), 1 GiB / 1 CPU, request-based billing (`cpu_idle = true`), max 3 instances, public. `/recognize` answers 503 here — recognition runs on the recognition VM. `POST /retrain` starts the training VM (`AVC_TRAIN_INSTANCE`). |
| `google_cloud_run_v2_service.annotator` | The #12 image (`annotator.Dockerfile`), 4 GiB / 6 CPU, request-based billing (`cpu_idle = true`), one request at a time, max 2 instances, 10 minute timeout, private (only Pub/Sub push may invoke it). It writes to `captures/`, so it cannot trigger itself. |
| `google_storage_notification.raw_uploads` + `google_pubsub_topic.raw_uploads` | A bucket notification publishes only `raw/` `OBJECT_FINALIZE` events to a Pub/Sub topic. |
| `google_pubsub_subscription.raw_uploads` | Direct authenticated push subscription to the annotator with a 600 s ack deadline (matching the annotator timeout), 60–600 s exponential retry backoff, and a 30 minute retention cap so poison messages never loop overnight. |
| `google_artifact_registry_repository.images` | The `auto-checkout` Docker repository for `api`, `annotator`, and `gpu` images. |
| `google_compute_instance.recognize` | Recognition VM `avc-recognize`: `recognize_machine_type` (default `c3-standard-8`, no GPU) on Debian 12, 50 GB disk. Startup script ([`recognize-startup.sh.tftpl`](recognize-startup.sh.tftpl)) pulls `gpu:latest` and runs FastAPI + YOLO on `:8000` watching `gs://<bucket>/models/latest.json`; it stops itself after 15 minutes with no product detected. |
| `google_compute_instance.gpu` | Training VM `avc-gpu`: `gpu_machine_type` (default `g2-standard-4`) + 1× `nvidia-l4` on the Deep Learning VM image, stopped by default. Every boot runs one retrain ([`train-startup.sh.tftpl`](train-startup.sh.tftpl): `python -m app.training` in `gpu:latest`) and powers off; `max_run_duration` stops it after 180 minutes whatever happens. Progress goes to `gs://<bucket>/training/status.json`. |
| `google_compute_address.gpu` | Regional static external IP of the recognition VM, so the kiosk's `VITE_API_URL` survives stop and start (it was the #21 box's; the name is kept so the address is). |
| `google_compute_firewall.gpu_allow` + `gpu_deny_other` | Allows TCP `8000` and `22` only from `allowed_cidrs` (priority 900) and explicitly denies all other sources (priority 950, overriding `default-allow-ssh`). |
| `google_billing_budget.project` (optional) | Monthly project budget emailing the billing admins at 50/90/100% spend. Created only when `billing_account_id` is set — see [Billing safety](#billing-safety). |
| Service accounts + IAM | `avc-api`, `avc-annotator`, `avc-pubsub-push`, `avc-recognize` and `avc-gpu`, least-privilege (below). |

IAM: the API reads the whole bucket (`objectViewer`) and the annotator reads via a get-only custom
role; both write through the predefined `roles/storage.objectAdmin`, granted **unconditionally on
the bucket**. GCS splits `storage.objects.create` from `storage.objects.update` (unlike S3's
`PutObject`, which covers both), so an overwrite such as a catalog rename needs `update`.
Conditional grants and a custom create+update role both still 403'd on the conditional overwrite
(`ifGenerationMatch`) of `catalog.json`; `objectAdmin` reliably covers it. The bucket is private and
single-purpose, so app-wide object access is acceptable. The API also signs browser upload policies
through IAM signBlob using its own identity (`serviceAccountTokenCreator` on itself). Three
Google-managed service agents are granted roles: the Cloud Storage agent publishes object events to
Pub/Sub, the Pub/Sub agent mints OIDC push tokens as `avc-pubsub-push`, and the Cloud Run agent
pulls the private images.

`avc-gpu` (the training VM) gets `roles/storage.objectViewer` on the bucket (reads `catalog.json`,
`captures/`, `raw/`, `datasets/`, `models/`), `roles/storage.objectAdmin` conditioned to
`datasets/`, `models/` and `training/` (retrains, model promotion and run progress), and
`roles/artifactregistry.reader` on `auto-checkout`. `avc-recognize` (the recognition VM) gets
`objectViewer` on the bucket, `artifactregistry.reader`, and `roles/compute.instanceAdmin.v1` scoped
to its own instance so the idle-stop cron can stop itself. `avc-api` gets a custom role with only
`compute.instances.get` and `compute.instances.start`, on the training VM only, for `POST /retrain`.

The annotator's `storage.objects.list` is a separate unconditional custom role: GCS IAM conditions
cannot scope a *list* to a prefix (`objectListPrefix` works only in credential access boundaries).
List returns object names only, never data.

The bucket name (`bucket_name`) and team IP CIDRs (`allowed_cidrs`) are set in `terraform.tfvars`
(copy [`terraform.tfvars.example`](terraform.tfvars.example); `terraform.tfvars` is git-ignored).

### Deploy and teardown

From the repository root, with the gcloud CLI, Terraform, and Docker installed, authenticated to a
billed GCP project (`gcloud auth login` and `gcloud auth application-default login`) with at least
1 GPU in both `GPUS_ALL_REGIONS` and `us-central1` `NVIDIA_L4_GPUS`:

```bash
infra/vm.sh push                   # build + push the VM image first
infra/deploy.sh                    # builds + pushes Cloud Run images, then terraform apply
```

Publish the starter 4-product checkpoint into the bucket so the recognition VM can load it immediately
(`--force` skips the swipe-clip gate, which needs a dataset with swipe captures first):

```bash
uv run python ml/scripts/publish_model.py ml/model/best.pt gs://<bucket_name> --force
```

`deploy.sh` first applies just the Artifact Registry repository (the images must exist before the
services), builds and pushes both Cloud Run images, then applies the full stack. On a brand-new
project the Cloud Storage or Pub/Sub service agent may not exist yet; if the apply fails on
`gcs_publisher` or `pubsub_token_creator`, provision it once and re-run:

```bash
gcloud beta services identity create --project=PROJECT_ID --service=storage.googleapis.com
gcloud beta services identity create --project=PROJECT_ID --service=pubsub.googleapis.com
```

Terraform outputs:
- `api_url` — set `frontend/.env` `VITE_CAPTURE_API_URL` to this.
- `recognize_url` (`http://<recognize_ip>:8000`) — set `frontend/.env` `VITE_API_URL` to this.
- `recognize_instance`, `recognize_zone`, `recognize_ip`, `train_instance`, `train_zone`, and `bucket_name`.

### VM lifecycle (`infra/vm.sh`)

The recognition VM costs roughly US$0.40/h while running (list price) and US$0/h for compute while
stopped. Start it for sessions and stop it when finished:

```bash
infra/vm.sh push                   # build infra/gpu.Dockerfile and push gpu:latest (both VMs run it)
infra/vm.sh start                  # start the recognition VM, wait for /health, print its URL
infra/vm.sh status                 # both VMs' state, the static URL, and /health
infra/vm.sh stop                   # stop the recognition VM
```

The training VM (~US$0.71/h) needs no commands: "Start training" in the console calls
`POST /retrain` on the capture API, which starts it, and it powers off when the run ends. To watch
a run's full log: `gcloud compute instances get-serial-port-output avc-gpu --zone=<train_zone>`.
Starting it by hand also starts a retrain.

**Idle stop (recognition VM):** Every boot installs `/usr/local/bin/avc-idle-stop.sh` and
`/etc/cron.d/avc-idle-stop`. The container touches `/run/avc-idle/last-detection` whenever `/recognize` finds a product, and cron checks its age every
minute; after 15 minutes with no product (`gpu_idle_minutes`), the VM stops itself through the
Compute REST API using its service account's metadata-server token — no gcloud needed on the box.
CPU load is not the signal because an open kiosk tab keeps inference busy on empty frames. `/run` is tmpfs, so starting the VM always gives a fresh 15-minute window.

### Billing safety

Four layers keep a forgotten VM from draining credits:

1. **Idle stop** (above) — the recognition VM stops itself after 15 minutes with no product detected, even with a kiosk tab left open. A failed stop
   is logged loudly (`journalctl -t avc-idle-stop`) and retried every minute.
2. **One run per boot** — the training VM powers off when its retrain ends or fails, and
   `max_run_duration` stops it after 180 minutes regardless (raised from 90 minutes so 3-seed runs with motion blur can finish).
3. **Manual stop** — `infra/vm.sh stop` after a session; `infra/vm.sh status` shows both VMs.
4. **Budget alerts** — set `billing_account_id` in `terraform.tfvars` and the stack creates a
   monthly project budget (`monthly_budget_amount`, default 50 in `budget_currency`) that emails
   the billing account admins at 50%, 90%, and 100% of spend, plus a forecasted-100% alert. This
   fires even if the idle stop breaks.

While stopped, compute is US$0; the disks (100 GB training, 50 GB recognition, pd-balanced, ~US$15/month)
and static IP (~US$4/month) remain. `terraform destroy` removes the VMs, IP, and disks (the bucket
is retained).

Verify the idle stop after the first boot:

```bash
gcloud compute ssh avc-recognize --zone=us-central1-a --command='systemctl is-active cron && cat /etc/cron.d/avc-idle-stop'
gcloud compute ssh avc-recognize --zone=us-central1-a --command='sudo journalctl -t avc-idle-stop -n 20 --no-pager'
```

Teardown keeps the bucket (captures and models are retained):

```bash
terraform -chdir=infra state rm google_storage_bucket.capture
terraform -chdir=infra destroy -var="api_image=unused" -var="annotator_image=unused"
```

When redeploying later against the retained bucket, import it back into state before running `infra/deploy.sh`:

```bash
terraform -chdir=infra import -var="api_image=unused" -var="annotator_image=unused" google_storage_bucket.capture <bucket_name>
```

The capture API stores to `AVC_STORE` (`gs://<bucket>` in the stack). Locally it defaults to the
directory `ml/data/pipeline`, so the API runs with no GCP account; `POST /captures` then points the
browser at a local upload route instead of a signed GCS POST.

### Images

- `api.Dockerfile` — capture API Cloud Run image: uv default dependencies, the app, and the shared
  `ml/scripts/store.py` (uvicorn on `$PORT`, default 8080).
- `annotator.Dockerfile` — annotator Cloud Run image (see [`../ml/README.md`](../ml/README.md)).
- `gpu.Dockerfile` — the image both VMs run: `uv sync --frozen --no-dev --group ml` (CUDA PyTorch,
  which falls back to CPU on the recognition VM, Ultralytics, headless OpenCV), baked `yolo11s.pt`
  base weights + plot font (so retrains work without first-run downloads), `backend/app`,
  `ml/scripts`, and `ml/configs`. Uvicorn on `:8000` by default; the training VM runs
  `python -m app.training` instead, with `--shm-size=4g` for PyTorch DataLoader workers.