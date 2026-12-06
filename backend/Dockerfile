# syntax=docker/dockerfile:1.7

# --- frontend build -------------------------------------------------------
FROM node:22-alpine AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# --- runtime --------------------------------------------------------------
FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    MIHP_DATA_DIR=/data \
    MIHP_FRONTEND_DIST=/app/web

WORKDIR /app

# tzdata is required for the Asia/Shanghai calendar math on slim images.
RUN apt-get update \
    && apt-get install -y --no-install-recommends tzdata \
    && rm -rf /var/lib/apt/lists/*

COPY backend/pyproject.toml backend/README.md ./
COPY backend/mihp ./mihp
RUN pip install .

COPY --from=web /web/dist /app/web

RUN useradd --create-home --uid 10001 mihp \
    && mkdir -p /data \
    && chown -R mihp:mihp /data /app

USER mihp
VOLUME ["/data"]
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3).status == 200 else 1)"]

CMD ["uvicorn", "mihp.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
