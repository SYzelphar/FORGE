# syntax=docker/dockerfile:1
# FORGE application image: the React UI is built once and served by the FastAPI backend on one port.
# Start everything with:   docker compose up --build      (see compose.yaml)
#
# Test execution uses a separate, locked-down image (docker/runner.Dockerfile) and is opt-in under
# Compose, because it needs the host's Docker socket (compose.sandbox.yaml, ADR-026).

# --- 1. Build the UI -----------------------------------------------------------------------------
FROM node:26-slim AS ui
WORKDIR /ui
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/index.html frontend/tsconfig.json frontend/vite.config.ts ./
COPY frontend/src ./src
RUN npm run build

# --- 2. Backend runtime ----------------------------------------------------------------------------
FROM python:3.14-slim AS app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# git: FORGE's hardened clone of public repositories (ingestion/git_clone.py).
RUN apt-get update \
    && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY backend/requirements.txt backend/requirements.txt
# CPU build of PyTorch (as in the README), then the pinned requirements.
RUN pip install torch==2.15.0 --index-url https://download.pytorch.org/whl/cpu \
    && pip install -r backend/requirements.txt

COPY backend/app backend/app
COPY --from=ui /ui/dist frontend/dist

# Non-root at runtime. /data (index, repositories, SQLite) and /models (Hugging Face cache) are volumes;
# creating them here owned by the app user makes fresh named volumes writable for it.
RUN useradd --uid 10001 --create-home --shell /usr/sbin/nologin forge \
    && mkdir -p /data /models \
    && chown forge:forge /data /models
USER forge

ENV FORGE_DATA_DIR=/data \
    HF_HOME=/models \
    FORGE_FRONTEND_DIR=/app/frontend/dist \
    FORGE_IN_CONTAINER=1
EXPOSE 8000
# 0.0.0.0 inside the container only; compose.yaml publishes the port on 127.0.0.1 (this machine) alone.
CMD ["python", "-m", "uvicorn", "app.main:app", "--app-dir", "backend", "--host", "0.0.0.0", "--port", "8000"]

# --- 3. Opt-in variant: the same app plus the Docker CLI ------------------------------------------------
# Used only by compose.sandbox.yaml, which also mounts the host's Docker socket so FORGE can start its
# sandbox containers. The default image (target "app") has no Docker CLI at all.
FROM app AS sandbox
COPY --from=docker:29-cli /usr/local/bin/docker /usr/local/bin/docker
