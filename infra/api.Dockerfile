# Capture API Cloud Run image (issue #14): the FastAPI app unchanged. Default dependencies
# only (no ml group), so /recognize answers 503 here — recognition runs on the GPU box (#21).
# Build from the repo root:  docker build -f infra/api.Dockerfile -t avc-api .
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim

WORKDIR /app

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev

COPY backend/app ./app
# Shared Store and swipe vote as top-level modules; uvicorn adds /app to sys.path.
COPY ml/scripts/store.py ml/scripts/swipe.py ./

ENV PATH="/app/.venv/bin:$PATH"

EXPOSE 8080
# Cloud Run injects PORT; 8080 is its default and the local fallback.
CMD uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8080}