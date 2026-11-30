# Annotator Cloud Run image (issue #12): GCS raw/{capture_id}/source.<ext> -> captures/{capture_id}/,
# triggered by Eventarc. Build from the repo root:  docker build -f infra/annotator.Dockerfile -t annotator .
# Run locally against fake-gcs-server: see ml/README.md.
FROM python:3.12-slim-bookworm AS base

# CPU PyTorch; ultralytics pulls opencv-python, which needs GUI libraries the slim image lacks,
# so swap in the headless build of the same version.
RUN pip install --no-cache-dir torch==2.11.0 torchvision==0.26.0 --index-url https://download.pytorch.org/whl/cpu \
    && pip install --no-cache-dir ultralytics==8.4.211 \
    && v=$(pip show opencv-python | sed -n 's/^Version: //p') \
    && pip uninstall -y opencv-python \
    && pip install --no-cache-dir "opencv-python-headless==$v" \
    && pip install --no-cache-dir "google-cloud-storage>=3,<4" "fastapi>=0.115,<1" "uvicorn>=0.34,<1"

ENV YOLO_CONFIG_DIR=/tmp/Ultralytics
WORKDIR /app
COPY ml/scripts/store.py ml/scripts/annotate.py ml/scripts/annotator_server.py ./

# Save the shape prompts into the weights here, so the final image ships 71 MB of weights
# and not YOLOE's 600 MB text encoder
FROM base AS weights
# Only this stage needs git and CLIP (ultralytics installs it from GitHub to encode the prompts)
RUN apt-get update && apt-get install -y --no-install-recommends git \
    && pip install --no-cache-dir git+https://github.com/ultralytics/CLIP.git
RUN mkdir /build && ANNOTATOR_WEIGHTS=/build/yoloe-11l-shapes.pt python -c "import annotate; annotate.model()"

FROM base
ARG ANNOTATOR_IMAGE=annotator:local
ENV YOLO_OFFLINE=1 \
    ANNOTATOR_WEIGHTS=/app/yoloe-11l-shapes.pt \
    ANNOTATOR_IMAGE=${ANNOTATOR_IMAGE}
COPY --from=weights /build/yoloe-11l-shapes.pt ./
EXPOSE 8080
# Cloud Run injects PORT; 8080 is its default and the local fallback.
CMD uvicorn annotator_server:app --host 0.0.0.0 --port ${PORT:-8080}