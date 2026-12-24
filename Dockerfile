# PanelCraft AI server
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PANELCRAFT_ENV=production \
    PANELCRAFT_DB_PATH=/data/panelcraft.db

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY VERSION CHANGELOG.md ./
COPY backend ./backend
COPY frontend ./frontend

RUN useradd --system --uid 10001 --no-create-home panelcraft && install -d -o panelcraft /data
USER panelcraft
VOLUME /data

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3)"]

# FORWARDED_ALLOW_IPS (see docker-compose.yml) names the proxies whose client address is trusted.
CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2", "--proxy-headers", "--no-server-header"]
