# syntax=docker/dockerfile:1

# 1. The SPA, built to web/dist.
FROM node:22-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

# 2. The hub: the locked runtime dependencies, the package and the built SPA.
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.9.18 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never
WORKDIR /app
# Dependencies before the source, so a code change reuses this layer; uv's cache stays out of it.
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --no-install-project
COPY src/ src/
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev
COPY --from=web /web/dist web/dist

# At run time uv only starts the hub: the venv is complete (UV_NO_SYNC) and the user has no
# home for a cache (UV_NO_CACHE).
ENV SONOS_HUB_STATIC_DIR=/app/web/dist \
    SONOS_HUB_DB_PATH=/data/hub.db \
    UV_NO_SYNC=1 \
    UV_NO_CACHE=1
# uid 1000: the usual first user on the host, so a ./data it creates is writable here.
RUN useradd --uid 1000 --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin hub \
    && mkdir /data && chown hub:hub /data
USER hub
VOLUME /data
# HTTP (SONOS_HUB_PORT) and the UPnP event listener (SONOS_HUB_EVENT_PORT); compose uses the
# host network, so these are documentation.
EXPOSE 8080 1401

# The slim image has no curl.
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.environ.get('SONOS_HUB_PORT', '8080') + '/api/health', timeout=4)"]

CMD ["uv", "run", "--no-dev", "sonos-hub"]
