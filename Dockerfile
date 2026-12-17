FROM node:22-alpine AS frontend-builder

WORKDIR /frontend

COPY frontend/package*.json ./
RUN npm install

COPY frontend ./
RUN npm run build

FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/backend \
    MARKET_MONITOR_CONFIG_DIR=/app/config \
    TZ=Asia/Shanghai

WORKDIR /app

COPY pyproject.toml ./
COPY backend ./backend
COPY config ./config
COPY scripts ./scripts
COPY --from=frontend-builder /frontend/dist ./frontend/dist
RUN pip install --no-cache-dir .

RUN mkdir -p /data

EXPOSE 8000

CMD ["uvicorn", "market_monitor.api.app:app", "--host", "0.0.0.0", "--port", "8000"]
