# GPU recognition and retrain image (issues #21 and #16): FastAPI backend + CUDA PyTorch +
# Ultralytics + ml/scripts + ml/configs in the repo directory layout so both /recognize and
# future retrain runs work in the same container.
# Build from the repo root:  docker build -f infra/gpu.Dockerfile -t avc-gpu .
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim

# libgomp1 (OpenMP for PyTorch/OpenCV) and libglib2.0-0 (OpenCV runtime) on slim Debian.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libglib2.0-0 libgomp1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    YOLO_CONFIG_DIR=/tmp/Ultralytics \
    MPLCONFIGDIR=/tmp/matplotlib \
    AVC_MODEL_CACHE_DIR=/tmp/avc-models

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-cache --group ml

# Bake what a retrain would otherwise download at run time: yolo11s.pt (the COCO weights
# ml/configs/train.yaml starts from, saved as /app/yolo11s.pt so `model=yolo11s.pt` resolves)
# and the plot font, into YOLO_CONFIG_DIR. (Ultralytics 8.4's AMP check builds its own model.)
RUN .venv/bin/python -c "from ultralytics import YOLO; from ultralytics.utils.checks import check_font; YOLO('yolo11s.pt'); check_font('Arial.ttf')" \
    && test -s yolo11s.pt

# Preserve the repo layout so backend/app/__init__.py adds /app/ml/scripts to sys.path
# and ml/scripts/dataset.py finds /app/backend/app/catalog.json without path overrides.
COPY backend/app ./backend/app
COPY ml/scripts ./ml/scripts
COPY ml/configs ./ml/configs

# Local Docker Compose only: download the live model's weights and its matching catalog from the
# GitHub release and check their SHA-256, so /recognize answers without cloud access. The
# recognition VM leaves these empty and loads the live model and catalog from the bucket instead.
ARG MODEL_URL=
ARG MODEL_SHA256=
ARG CATALOG_URL=
ARG CATALOG_SHA256=
RUN if [ -n "$MODEL_URL" ]; then \
      mkdir -p ml/model ml/data/pipeline \
      && .venv/bin/python -c "import sys, urllib.request; urllib.request.urlretrieve(sys.argv[1], sys.argv[2])" "$MODEL_URL" ml/model/best.pt \
      && echo "$MODEL_SHA256  ml/model/best.pt" | sha256sum -c - \
      && .venv/bin/python -c "import sys, urllib.request; urllib.request.urlretrieve(sys.argv[1], sys.argv[2])" "$CATALOG_URL" ml/data/pipeline/catalog.json \
      && echo "$CATALOG_SHA256  ml/data/pipeline/catalog.json" | sha256sum -c -; \
    fi

ENV PATH="/app/.venv/bin:$PATH"

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--app-dir", "backend", "--host", "0.0.0.0", "--port", "8000"]
