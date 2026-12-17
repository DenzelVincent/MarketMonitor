FROM node:22-alpine AS frontend-builder

WORKDIR /frontend

COPY frontend/package*.json ./
RUN npm install --no-audit --no-fund

COPY frontend ./
RUN npm run build

FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/backend \
    MARKET_MONITOR_CONFIG_DIR=/app/config \
    MARKET_MONITOR_ENABLE_SCHEDULER=1 \
    MARKET_MONITOR_FRONTEND_DIST=/app/frontend/dist \
    TZ=Asia/Shanghai

WORKDIR /app

COPY pyproject.toml ./
COPY backend ./backend
COPY config ./config
COPY scripts ./scripts
COPY --from=frontend-builder /frontend/dist ./frontend/dist
RUN pip install --no-cache-dir .

RUN mkdir -p /data

HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3)" || exit 1

EXPOSE 8000

CMD ["uvicorn", "market_monitor.api.app:app", "--host", "0.0.0.0", "--port", "8000"]
