# Infrastructure

## Local

The Dockerfiles build the local backend and kiosk frontend. From the repository root:

```bash
docker compose up --build
```

- `backend.Dockerfile` — the FastAPI app (uvicorn on :8000).
- `frontend.Dockerfile` — the Svelte kiosk built and served by nginx on :80.

## GCP capture stack (issue #14)

[`main.tf`](main.tf) is a Terraform stack deployed to `us-central1`. It runs the capture API and
the #12 annotator; recognition (#21) and retrain (#16) add resources later. GCP has no SAM
equivalent — Terraform is the infrastructure-as-code layer, and [`deploy.sh`](deploy.sh) wraps the
image build/push that SAM used to do itself.

| Resource | What it is |
| --- | --- |
| `google_storage_bucket.capture` | One GCS bucket for `raw/`, `captures/`, `datasets/`, `models/`. Uniform access, public access prevented; CORS allows POST from the console origins. `prevent_destroy`, so teardown never deletes captures or models. |
| `google_cloud_run_v2_service.api` | The FastAPI app on Cloud Run (`api.Dockerfile`, default dependencies only), 1 GiB / 1 CPU, request-based billing (`cpu_idle = true`), max 3 instances, public. `/recognize` answers 503 here — recognition runs on the GPU box (#21). |
| `google_cloud_run_v2_service.annotator` | The #12 image (`annotator.Dockerfile`), 4 GiB / 6 CPU, request-based billing (`cpu_idle = true`), one request at a time, max 2 instances, 10 minute timeout, private (only Pub/Sub push may invoke it). It writes to `captures/`, so it cannot trigger itself. |
| `google_storage_notification.raw_uploads` + `google_pubsub_topic.raw_uploads` | A bucket notification publishes only `raw/` `OBJECT_FINALIZE` events to a Pub/Sub topic. |
| `google_pubsub_subscription.raw_uploads` | Direct authenticated push subscription to the annotator with a 600 s ack deadline (matching the annotator timeout), 60–600 s exponential retry backoff, and a 30 minute retention cap so poison messages never loop overnight. |
| `google_artifact_registry_repository.images` | The `auto-checkout` Docker repository the images are pushed to. |
| Service accounts + IAM | `avc-api`, `avc-annotator`, `avc-pubsub-push`, least-privilege (below). |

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

The annotator's `storage.objects.list` is a separate unconditional custom role: GCS IAM conditions
cannot scope a *list* to a prefix (`objectListPrefix` works only in credential access boundaries).
List returns object names only, never data.

The bucket name is a variable (`bucket_name`) so the trigger and the API's `AVC_STORE` can
reference it. Set a globally unique value in `terraform.tfvars` (copy
[`terraform.tfvars.example`](terraform.tfvars.example); `terraform.tfvars` is git-ignored).

### Deploy and teardown

From the repository root, with the gcloud CLI, Terraform, and Docker installed, authenticated to a
billed GCP project (`gcloud auth login` and `gcloud auth application-default login`):

```bash
infra/deploy.sh                    # builds + pushes the images, then terraform apply
```

`deploy.sh` first applies just the Artifact Registry repository (the images must exist before the
services), builds and pushes both images, then applies the full stack. On a brand-new project the
Cloud Storage or Pub/Sub service agent may not exist yet; if the apply fails on `gcs_publisher` or
`pubsub_token_creator`, provision it once and re-run:

```bash
gcloud beta services identity create --project=PROJECT_ID --service=storage.googleapis.com
gcloud beta services identity create --project=PROJECT_ID --service=pubsub.googleapis.com
```

Terraform outputs: `api_url` (set `frontend/.env` `VITE_CAPTURE_API_URL` to it) and `bucket_name`.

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