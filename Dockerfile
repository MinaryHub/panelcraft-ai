# syntax=docker/dockerfile:1
# PanelCraft AI — production container (FastAPI backend + web UI).
#
#   docker build -t panelcraft-ai .
#   docker run -p 127.0.0.1:8000:8000 -v panelcraft_data:/data panelcraft-ai
#
# The app has no login: publish the port on localhost or behind an authenticating proxy.
FROM python:3.12-slim-bookworm

ARG APP_UID=10001
ARG APP_GID=10001

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PANELCRAFT_DB_PATH=/data/panelcraft.db \
    UVICORN_WORKERS=2

WORKDIR /app

# Dependencies first so code changes do not invalidate this layer.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

RUN groupadd --system --gid "${APP_GID}" panelcraft \
 && useradd --system --uid "${APP_UID}" --gid panelcraft --home-dir /app --no-create-home --shell /usr/sbin/nologin panelcraft \
 && mkdir -p /data \
 && chown panelcraft:panelcraft /data

COPY --chmod=0755 deploy/docker-entrypoint.py /usr/local/bin/panelcraft-entrypoint
COPY VERSION CHANGELOG.md ./
COPY backend ./backend
COPY frontend ./frontend

VOLUME ["/data"]
EXPOSE 8000

# /api/health returns 503 when the database is unreachable.
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD ["python3", "-c", "import sys, urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4).status == 200 else 1)"]

# The entrypoint starts as root only to hand a pre-existing (root-owned) /data volume to
# the "panelcraft" user, then drops privileges before running the server. Start the
# container with `--user 10001:10001` to skip that step entirely.
ENTRYPOINT ["/usr/local/bin/panelcraft-entrypoint"]
CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-server-header"]
