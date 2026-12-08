# Auto Vision Checkout

Barcode-free self-checkout kiosk for grocery stores, powered by computer vision.

## Overview

Shoppers place items on the checkout surface. The planned system uses YOLO11 to recognize items and builds a cart from the product catalog. Staff use the manager console to review uncertain detections, manage the catalog, and monitor the kiosk.

The starter scaffold runs a Svelte kiosk screen and a FastAPI health endpoint. See the [planned architecture](docs/architecture.md) and the [design directory](docs/design/README.md).

## Tech Stack

| Layer | Technology |
| --- | --- |
| Frontend | Svelte and Vite |
| Backend | FastAPI |
| ML | YOLO11 and PyTorch (planned) |
| Cloud | GCP — Cloud Run, Cloud Storage, Pub/Sub (capture API + annotator) |

## Run Locally

Clone the repository and copy the example environment file.

```bash
git clone https://github.com/Sxres/Auto-Checkout.git
cd Auto-Checkout
cp .env.example .env
```

### With Docker Compose

```bash
docker compose up --build
```

The kiosk opens at [localhost:5173](http://localhost:5173). The API health check is at [localhost:8000/health](http://localhost:8000/health). Adjust the ports in the local environment file if needed.

### With uv and Node.js

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and Node.js 22.12 or later. From the repository root, start the API in one terminal. The Python version is pinned in `.python-version`; uv fetches it automatically if it is not already installed.

```bash
uv sync
cd backend
uv run uvicorn app.main:app --reload
```

`uv sync` creates the virtual environment and installs everything from `uv.lock`. Add dependencies with `uv add <package>` (or `uv add --dev <package>` for development tools).

Start the kiosk in a second terminal.

```bash
cd frontend
npm ci
npm run dev
```

## Deploy to GCP

The capture API and annotator deploy to Cloud Run with Terraform from [`infra/main.tf`](infra/main.tf)
into `us-central1` (issue #14). You need the [gcloud CLI](https://cloud.google.com/sdk/docs/install),
[Terraform](https://developer.hashicorp.com/terraform/install), Docker, and a billed GCP project
whose deploying user can use Cloud Run, Cloud Storage, Artifact Registry, Pub/Sub, and IAM.

1. Copy [`infra/terraform.tfvars.example`](infra/terraform.tfvars.example) to `infra/terraform.tfvars`
   and set your `project_id` and a globally unique `bucket_name`.
2. Build the container images (needs Docker), push them to Artifact Registry, and create the stack:

   ```bash
   infra/deploy.sh
   ```

3. Point the console at the stack. From the Terraform outputs, set `frontend/.env`:

   ```bash
   VITE_CAPTURE_API_URL=<api_url output>
   ```

4. Import the 4 starter products into the bucket (the upload triggers the annotator):

   ```bash
   uv run python ml/scripts/import_fooddata.py ml/data/fooddata gs://<bucket_name output>
   ```

`/recognize` answers 503 on the capture API — recognition runs on the recognition VM (#21, #28). Teardown
removes everything except the bucket (captures and models are retained):

```bash
terraform -chdir=infra state rm google_storage_bucket.capture
terraform -chdir=infra destroy -var="api_image=unused" -var="annotator_image=unused"
```

See [`infra/README.md`](infra/README.md) for the stack's resources and [`ml/README.md`](ml/README.md)
for the capture contract and the annotation pipeline.

## Project Structure

| Path | Purpose |
| --- | --- |
| `docs/` | Architecture and a directory for design references |
| `frontend/` | Svelte kiosk UI |
| `backend/app/` | FastAPI routes and checkout business logic |
| `backend/inference/` | YOLO11 model loading and prediction |
| `backend/tests/` | API and business logic tests |
| `ml/` | Training configurations, notebooks, and scripts |
| `ml/data/` | Local dataset files, ignored by Git |
| `infra/` | Dockerfiles and deployment configuration |

## Checks

After installing the backend and frontend dependencies, run these commands from the repository root.

```bash
cd backend
uv run ruff check .
uv run python -m pytest
cd ../frontend
npm run build
```

## Roadmap

- [x] Figma prototype
- [x] Runnable repository scaffold
- [ ] Baseline detection model and dataset
- [ ] Cart, catalog, and checkout API
- [ ] Customer and manager workflows
- [ ] Cloud deployment
- [ ] Payment integration

## License

See the [MIT license](LICENSE).

## Acknowledgments

- Ultralytics YOLO
