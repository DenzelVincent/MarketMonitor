FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/backend \
    MARKET_MONITOR_CONFIG_DIR=/app/config \
    TZ=Asia/Shanghai

WORKDIR /app

COPY pyproject.toml ./
RUN pip install --no-cache-dir \
    "duckdb>=1.1" "fastapi>=0.115" "httpx>=0.27" "apscheduler>=3.10" \
    "pyyaml>=6.0" "tzdata>=2024.1" "uvicorn>=0.30"

COPY backend ./backend
COPY config ./config
COPY scripts ./scripts

RUN mkdir -p /data

EXPOSE 8000

CMD ["uvicorn", "market_monitor.api.app:app", "--host", "0.0.0.0", "--port", "8000"]
