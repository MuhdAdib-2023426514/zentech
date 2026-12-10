FROM python:3.12-slim

ARG APP_VERSION=0.1.0

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    APP_VERSION=${APP_VERSION} \
    DATABASE_PATH=/app/data/lead_router.db \
    FAQ_PATH=/app/data/faq.json

# Install uv for fast, lockfile-reproducible dependency resolution
COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /uvx /bin/

WORKDIR /app

# Install runtime dependencies first for Docker layer caching
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
COPY data/faq.json ./data/faq.json

RUN uv sync --frozen --no-dev \
    && useradd --create-home --shell /bin/bash appuser \
    && mkdir -p /app/data \
    && chown -R appuser:appuser /app

USER appuser

EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)"]

CMD [".venv/bin/uvicorn", "lead_router.main:app", "--host", "0.0.0.0", "--port", "8000"]
