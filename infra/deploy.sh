#!/usr/bin/env bash
# Build, push, and deploy the capture stack (issue #14 on GCP). Needs gcloud, Docker, Terraform.
# Usage: infra/deploy.sh   (project from `gcloud config get-value project`, or PROJECT=...)
set -euo pipefail
cd "$(dirname "$0")/.."

PROJECT=${PROJECT:-$(gcloud config get-value project)}
REGION=${REGION:-us-central1}
REGISTRY="$REGION-docker.pkg.dev/$PROJECT/auto-checkout"
# A unique tag per deploy so Cloud Run rolls a fresh revision. A fixed :latest tag would leave
# Terraform seeing no image change, and the old revision would keep running.
TAG=${TAG:-$(date +%Y%m%d-%H%M%S)}

terraform -chdir=infra init
# The registry must exist before the first push; -target pulls in its API enablement too.
terraform -chdir=infra apply -target=google_artifact_registry_repository.images \
  -var="api_image=$REGISTRY/api:$TAG" \
  -var="annotator_image=$REGISTRY/annotator:$TAG"

gcloud auth configure-docker "$REGION-docker.pkg.dev" --quiet
docker build -f infra/api.Dockerfile -t "$REGISTRY/api:$TAG" .
docker build -f infra/annotator.Dockerfile -t "$REGISTRY/annotator:$TAG" .
docker push "$REGISTRY/api:$TAG"
docker push "$REGISTRY/annotator:$TAG"

terraform -chdir=infra apply \
  -var="api_image=$REGISTRY/api:$TAG" \
  -var="annotator_image=$REGISTRY/annotator:$TAG"

terraform -chdir=infra output