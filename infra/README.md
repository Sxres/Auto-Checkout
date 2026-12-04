# Infrastructure

## Local

The Dockerfiles build the local backend and kiosk frontend. From the repository root:

```bash
docker compose up --build
```

- `backend.Dockerfile` — the FastAPI app (uvicorn on :8000).
- `frontend.Dockerfile` — the Svelte kiosk built and served by nginx on :80.

## GCP stack (issues #14 and #21)

[`main.tf`](main.tf) is a Terraform stack deployed to `us-central1`. It runs the capture API and
the #12 annotator on Cloud Run plus the Compute Engine L4 GPU box that serves `/recognize` (#21)
and hosts future retrains (#16). GCP has no SAM equivalent — Terraform is the infrastructure-as-code
layer, [`deploy.sh`](deploy.sh) builds/pushes the Cloud Run images and applies the stack, and
[`gpu.sh`](gpu.sh) manages the GPU image and VM lifecycle.

| Resource | What it is |
| --- | --- |
| `google_storage_bucket.capture` | One GCS bucket for `raw/`, `captures/`, `datasets/`, `models/`. Uniform access, public access prevented; CORS allows POST from the console origins. `prevent_destroy`, so teardown never deletes captures or models. |
| `google_cloud_run_v2_service.api` | The FastAPI app on Cloud Run (`api.Dockerfile`, default dependencies only), 1 GiB / 1 CPU, request-based billing (`cpu_idle = true`), max 3 instances, public. `/recognize` answers 503 here — recognition runs on the GPU box (#21). |
| `google_cloud_run_v2_service.annotator` | The #12 image (`annotator.Dockerfile`), 4 GiB / 6 CPU, request-based billing (`cpu_idle = true`), one request at a time, max 2 instances, 10 minute timeout, private (only Pub/Sub push may invoke it). It writes to `captures/`, so it cannot trigger itself. |
| `google_storage_notification.raw_uploads` + `google_pubsub_topic.raw_uploads` | A bucket notification publishes only `raw/` `OBJECT_FINALIZE` events to a Pub/Sub topic. |
| `google_pubsub_subscription.raw_uploads` | Direct authenticated push subscription to the annotator with a 600 s ack deadline (matching the annotator timeout), 60–600 s exponential retry backoff, and a 30 minute retention cap so poison messages never loop overnight. |
| `google_artifact_registry_repository.images` | The `auto-checkout` Docker repository for `api`, `annotator`, and `gpu` images. |
| `google_compute_instance.gpu` | Compute Engine `gpu_machine_type` (default `g2-standard-4`: 4 vCPU, 16 GB RAM; `g2-standard-8` for faster retrains) + 1× `nvidia-l4` (24 GB VRAM) on Ubuntu 22.04 Deep Learning Base GPU VM (`common-cu129-ubuntu-2204-nvidia-580`). Startup script ([`gpu-startup.sh.tftpl`](gpu-startup.sh.tftpl)) pulls `gpu:latest` and runs FastAPI + YOLO on `:8000` watching `gs://<bucket>/models/latest.json`. |
| `google_compute_address.gpu` | Regional static external IP so the kiosk's `VITE_API_URL` survives stop and start. |
| `google_compute_firewall.gpu_allow` + `gpu_deny_other` | Allows TCP `8000` and `22` only from `allowed_cidrs` (priority 900) and explicitly denies all other sources (priority 950, overriding `default-allow-ssh`). |
| `google_billing_budget.project` (optional) | Monthly project budget emailing the billing admins at 50/90/100% spend. Created only when `billing_account_id` is set — see [Billing safety](#billing-safety). |
| Service accounts + IAM | `avc-api`, `avc-annotator`, `avc-pubsub-push`, and `avc-gpu`, least-privilege (below). |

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

`avc-gpu` (the Compute Engine VM service account) gets `roles/storage.objectViewer` on the bucket
(reads `catalog.json`, `captures/`, `raw/`, `datasets/`, `models/`), `roles/storage.objectAdmin`
conditioned to `datasets/` and `models/` (for #16 retrains and model promotion),
`roles/artifactregistry.reader` on `auto-checkout`, and `roles/compute.instanceAdmin.v1` scoped to
its own VM instance so the idle-stop cron can stop itself.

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
infra/gpu.sh push                  # build + push the GPU container image first
infra/deploy.sh                    # builds + pushes Cloud Run images, then terraform apply
```

Publish the starter 4-product checkpoint into the bucket so the GPU box can load it immediately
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
- `gpu_url` (`http://<gpu_ip>:8000`) — set `frontend/.env` `VITE_API_URL` to this.
- `gpu_instance_id`, `gpu_zone`, `gpu_ip`, and `bucket_name`.

### GPU box lifecycle (`infra/gpu.sh`)

The box costs roughly US$0.71/h while running and US$0/h for compute while stopped (the 100 GB
disk and static IP still cost ~US$14/month — see [Billing safety](#billing-safety)). Start it for
sessions and stop it when finished:

```bash
infra/gpu.sh push                  # build infra/gpu.Dockerfile and push gpu:latest
infra/gpu.sh start                 # start the VM, wait for /health, and print http://<gpu_ip>:8000
infra/gpu.sh status                # show VM state, static URL, and /health check
infra/gpu.sh stop                  # stop the VM
```

**Idle stop:** Every boot installs `/usr/local/bin/avc-idle-stop.sh` and `/etc/cron.d/avc-idle-stop`.
Cron samples 1-minute average CPU (from `/proc/stat` deltas) and GPU utilization every minute; after
60 consecutive minutes below 5% (`gpu_idle_minutes`), the VM stops itself through the Compute REST
API using its service account's metadata-server token — no gcloud needed on the box. The counter
lives in `/run/avc-idle` (tmpfs), so starting the VM always gives a fresh 60-minute window.

### Billing safety

Three layers keep a forgotten box from draining credits:

1. **Idle stop** (above) — the box stops itself after an hour below 5% CPU/GPU. A failed stop is
   logged loudly (`journalctl -t avc-idle-stop`) and retried every minute.
2. **Manual stop** — `infra/gpu.sh stop` after a session; `infra/gpu.sh status` shows whether the
   box is running. `gpu.sh start` prints the hourly cost as a reminder.
3. **Budget alerts** — set `billing_account_id` in `terraform.tfvars` and the stack creates a
   monthly project budget (`monthly_budget_amount`, default 50 in `budget_currency`) that emails
   the billing account admins at 50%, 90%, and 100% of spend, plus a forecasted-100% alert. This
   fires even if the idle stop breaks.

While stopped, compute is US$0; the 100 GB pd-balanced disk (~US$10/month) and static IP
(~US$4/month) remain. `terraform destroy` removes the VM, IP, and disk (the bucket is retained).

Verify the idle stop after the first boot:

```bash
gcloud compute ssh avc-gpu --zone=us-central1-a --command='systemctl is-active cron && cat /etc/cron.d/avc-idle-stop'
gcloud compute ssh avc-gpu --zone=us-central1-a --command='sudo journalctl -t avc-idle-stop -n 20 --no-pager'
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
- `gpu.Dockerfile` — Compute Engine GPU image: `uv sync --frozen --no-dev --group ml` (CUDA PyTorch,
  Ultralytics, headless OpenCV), baked `yolo11s.pt` base weights + plot font (so retrains work
  without first-run downloads), `backend/app`, `ml/scripts`, and `ml/configs` (uvicorn on `:8000`,
  launched with `--shm-size=4g` for PyTorch DataLoader workers).