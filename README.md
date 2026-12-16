# Auto Vision Checkout

Barcode-free self-checkout kiosk for grocery stores, powered by computer vision.

<p align="center">
  <img src="autocheckout.gif" alt="Animated walkthrough of the Auto Vision Checkout app" width="800">
</p>

Shoppers swipe groceries under a camera instead of scanning barcodes. YOLO11 watches the video
stream and rings items up as they pass; scans it is not sure about go to a human review queue;
approved corrections feed the next training run, which only goes live after passing an automated
swipe test. Staff run the catalog, review queue, and kiosk health from a manager console.
Payment is simulated, the point of the demo is the closed vision loop.

## How it works

### 1. Swipe to scan

The kiosk captures a webcam frame every 67 ms (15 fps). Each frame's top detection adds confidence to that
product, and the first product to clear the vote threshold is charged, so a fleeting false
positive never rings up. Ambiguous swipes and items removed at the kiosk quietly capture a frame
for review without interrupting checkout.

![Kiosk recognizing a Nutella swipe, with two items and a running total in the basket](docs/screenshots/kiosk.png)

### 2. Human review

Low-confidence, ambiguous, and removed-at-kiosk scans land in the review queue. A manager
confirms or corrects the product in one click; confirmed crops are stored in YOLO format and
folded into the next training dataset.

![Review queue with three flagged scans and the selected frame boxed for correction](docs/screenshots/manager-review.png)

### 3. Quality-gated retraining

Retraining runs three seeds on an on-demand GPU with motion-blur augmentation to match fast hand
swipes. Candidate weights must replay recorded checkout clips using the exact same voting logic
as the kiosk: regressions are refused, and passing models hot-swap with zero downtime.

![Retraining page with the live model and a history of passed and refused versions](docs/screenshots/manager-retraining.png)

### 4. Operate

The overview tracks today's checkouts, revenue, recognition rate, and kiosk uptime. Monitoring
watches API latency, model health, and alerts, and the catalog onboards new products from about
a minute of phone video per item.

![Manager overview with checkout chart, uptime history, and recent checkouts](docs/screenshots/manager-overview.png)

## Architecture

![Auto Vision Checkout 6-layer cloud architecture on GCP](docs/cloud-architecture.png)

## Tech Stack

| Layer | Technology |
| --- | --- |
| Frontend | Svelte and Vite |
| Backend | FastAPI |
| ML | YOLO11 and PyTorch (Ultralytics) |
| Cloud | GCP — Cloud Run, Cloud Storage, Pub/Sub (capture API + annotator), Compute Engine (recognition + training VMs) |

## Run Locally

Two commands clone the repository and start the kiosk, the API, and the live model with Docker Compose.

```bash
git clone https://github.com/Sxres/Auto-Checkout.git
docker compose -f Auto-Checkout/docker-compose.yml up --build
```

The kiosk opens at [localhost:5173](http://localhost:5173), and the API answers at [localhost:8000/health](http://localhost:8000/health). The first build downloads PyTorch and takes several minutes. The build downloads the live model (version 20261211T005348Z, 6 products) and its product catalog from the repository's `model-20261211T005348Z` release and checks their SHA-256. The API serves the model with OpenVINO on the CPU, so swiping one of those 6 products gets a real prediction. To change the ports, copy `.env.example` to `.env` in the repository folder and edit it.

### With uv and Node.js

To run without Docker, clone the repository and work from its folder.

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

The camera needs `localhost` or HTTPS. Until a manager PIN is set in Settings, any 6 digits open
the manager console. Without a capture API the kiosk runs on in-browser demo data; point
`VITE_CAPTURE_API_URL` (and `VITE_API_URL` for recognition) at a running API to use real captures.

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
| `docs/` | Final report, cloud architecture diagram, decision log, runbook, model card, and load-test report |
| `docs/screenshots/` | Screenshots used in this README |
| `frontend/` | Svelte kiosk UI and manager console |
| `backend/app/` | FastAPI routes and checkout business logic |
| `backend/inference/` | YOLO11 model loading and prediction |
| `backend/tests/` | API and business logic tests |
| `ml/` | Training configurations, notebooks, and scripts |
| `ml/data/` | Local dataset files, ignored by Git |
| `infra/` | Dockerfiles and deployment configuration |

## Docs

The [final report](docs/final_report.pdf), [cloud architecture diagram](docs/cloud-architecture.png), [decision log](docs/decision_log.md), [runbook](docs/runbook.md), [model card](docs/model_card.md), and [load-test report](docs/load-test.md) are in `docs/`.

## AI-Use Log

Our team used OpenAI Codex, Claude Code, Gemini Antigravity, and Qwen during coding, debugging, and testing. We used them for initial repository scaffolding, boilerplate, syntax reference, and troubleshooting, and kept core design decisions, maturity ratings, and cost figures with the team.

| Tool | Used for | How we checked it |
| --- | --- | --- |
| OpenAI Codex | Initial repository scaffolding (folder structure and initial project setup, PR #1) | Reviewed the generated layout and code, and verified the local stack and tests |
| Claude Code | Boilerplate, syntax reference, and troubleshooting during coding, debugging, and testing | Reviewed each change, ran the tests and lint in CI, and tried the app by hand |
| Gemini Antigravity | Boilerplate, syntax reference, and troubleshooting during coding, debugging, and testing | Reviewed each change, ran the tests and lint in CI, and tried the app by hand |
| Qwen | Frontend coding help exclusively | Reviewed each change, ran the frontend build in CI, and tested the UI by hand |

All accuracy, latency, and throughput figures in this project come from our own training and benchmarking runs, and the team analyzed those results without AI input.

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
- [x] Baseline detection model and dataset
- [x] Cart, catalog, and checkout API
- [x] Customer and manager workflows
- [x] Cloud deployment
- [ ] Payment integration

## License

See the [MIT license](LICENSE).

## Acknowledgments

- Ultralytics YOLO
