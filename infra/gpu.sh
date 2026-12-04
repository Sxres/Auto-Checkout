#!/usr/bin/env bash
# Manage the Compute Engine GPU recognition box (issue #21).
# Needs gcloud (and Docker for `push`).
#
# Usage:
#   infra/gpu.sh push     Build infra/gpu.Dockerfile and push to Artifact Registry
#   infra/gpu.sh start    Start the GPU VM, wait until /health responds, and print its URL
#   infra/gpu.sh stop     Stop the GPU VM (stops hourly VM/GPU billing; keeps static IP)
#   infra/gpu.sh status   Show VM state, static URL, and /health status
set -euo pipefail
cd "$(dirname "$0")/.."

tf_out() {
  terraform -chdir=infra output -raw "$1" 2>/dev/null || true
}

PROJECT=${PROJECT:-$(gcloud config get-value project 2>/dev/null)}
REGION=${REGION:-us-central1}
INSTANCE=${INSTANCE:-$(tf_out gpu_instance_id)}
INSTANCE=${INSTANCE:-avc-gpu}
ZONE=${ZONE:-$(tf_out gpu_zone)}
ZONE=${ZONE:-us-central1-c}
REGISTRY="$REGION-docker.pkg.dev/$PROJECT/auto-checkout"

resolve_ip() {
  local ip
  ip=$(tf_out gpu_ip)
  if [[ -z "$ip" ]]; then
    ip=$(gcloud compute instances describe "$INSTANCE" \
      --project="$PROJECT" --zone="$ZONE" \
      --format='get(networkInterfaces[0].accessConfigs[0].natIP)' 2>/dev/null || true)
  fi
  echo "$ip"
}

cmd_push() {
  local tag="${TAG:-$(date +%Y%m%d-%H%M%S)}"
  gcloud auth configure-docker "$REGION-docker.pkg.dev" --quiet
  docker build -f infra/gpu.Dockerfile \
    -t "$REGISTRY/gpu:latest" \
    -t "$REGISTRY/gpu:$tag" .
  docker push "$REGISTRY/gpu:$tag"
  docker push "$REGISTRY/gpu:latest"
  echo "Pushed $REGISTRY/gpu:latest (and :$tag)"
  echo "If $INSTANCE is already running, stop and start it (or restart the container) to pull the new image."
}

cmd_start() {
  echo "Starting $INSTANCE in $ZONE..."
  gcloud compute instances start "$INSTANCE" --project="$PROJECT" --zone="$ZONE"

  local ip url
  ip=$(resolve_ip)
  if [[ -z "$ip" ]]; then
    echo "Started $INSTANCE, but could not determine its external IP." >&2
    exit 1
  fi
  url="http://$ip:8000"

  echo "Waiting for recognition API at $url/health (first boot, image pull, and CUDA warmup can take several minutes)..."
  local deadline=$((SECONDS + 600))
  while (( SECONDS < deadline )); do
    if curl -fsS --max-time 3 "$url/health" >/dev/null 2>&1; then
      echo ""
      echo "GPU box is ready: $url"
      echo "Set frontend/.env: VITE_API_URL=$url"
      echo "Billing: ~US$0.71/h while running. Auto-stops after ~1 h idle; manual stop: infra/gpu.sh stop"
      return 0
    fi
    printf '.'
    sleep 3
  done
  echo "" >&2
  echo "Timed out waiting for $url/health. Check startup logs with:" >&2
  echo "  gcloud compute ssh $INSTANCE --zone=$ZONE --command='sudo journalctl -u google-startup-scripts -n 80 --no-pager && sudo docker logs --tail 50 avc-gpu'" >&2
  exit 1
}

cmd_stop() {
  echo "Stopping $INSTANCE in $ZONE..."
  gcloud compute instances stop "$INSTANCE" --project="$PROJECT" --zone="$ZONE"
}

cmd_status() {
  local state ip url
  state=$(gcloud compute instances describe "$INSTANCE" \
    --project="$PROJECT" --zone="$ZONE" \
    --format='get(status)' 2>/dev/null || echo "NOT_FOUND")
  ip=$(resolve_ip)
  url="${ip:+http://$ip:8000}"

  echo "Instance: $INSTANCE ($ZONE)"
  echo "Status:   $state"
  if [[ -n "$url" ]]; then
    echo "URL:      $url"
  fi
  if [[ "$state" == "RUNNING" && -n "$url" ]]; then
    if curl -fsS --max-time 3 "$url/health" >/dev/null 2>&1; then
      echo "Health:   ok"
    else
      echo "Health:   unreachable (still booting, warming up, or blocked by allowed_cidrs)"
    fi
  fi
}

case "${1:-}" in
  push)   cmd_push ;;
  start)  cmd_start ;;
  stop)   cmd_stop ;;
  status) cmd_status ;;
  *)
    echo "Usage: $0 {push|start|stop|status}" >&2
    exit 2
    ;;
esac
