FROM ghcr.io/astral-sh/uv:0.12.2 AS uv-bin

FROM python:3.12-slim-bookworm

COPY --from=uv-bin /uv /uvx /usr/local/bin/

ENV HOME=/home/retailiq \
    PATH=/opt/venv/bin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_CACHE_DIR=/home/retailiq/.cache/uv \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_PYTHON_DOWNLOADS=never \
    STREAMLIT_SERVER_HEADLESS=true \
    STREAMLIT_SERVER_ADDRESS=0.0.0.0 \
    STREAMLIT_SERVER_PORT=8501 \
    STREAMLIT_BROWSER_GATHER_USAGE_STATS=false

RUN apt-get update \
    && apt-get install --no-install-recommends -y ca-certificates libgomp1 passwd \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 retailiq \
    && useradd --uid 10001 --gid 10001 --create-home --shell /usr/sbin/nologin retailiq \
    && mkdir -p /app /app/data/monitoring /app/data/vector_db/chroma \
        /home/retailiq/.cache/uv \
    && chown -R 10001:10001 /app /home/retailiq

WORKDIR /app

# Install locked dependencies first so application edits do not invalidate this layer.
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project

COPY --chown=10001:10001 README.md ./
COPY --chown=10001:10001 src/retailiq_capstone/ ./src/retailiq_capstone/
COPY --chown=10001:10001 ai_assistant/ ./ai_assistant/
COPY --chown=10001:10001 monitoring/ ./monitoring/
COPY --chown=10001:10001 apps/retailiq_monitor.py ./apps/retailiq_monitor.py
COPY --chown=10001:10001 scripts/container_init.py \
    scripts/container_smoke_test.py \
    scripts/container_support.py \
    scripts/prepare_container_model.py ./scripts/
COPY --chown=10001:10001 data/gold/ ./data/gold/
COPY --chown=10001:10001 data/warehouse/ ./data/warehouse/
COPY --chown=10001:10001 data/knowledge_base/ ./data/knowledge_base/

RUN uv sync --locked --no-dev

RUN chown -R 10001:10001 /home/retailiq/.cache

USER 10001:10001

# Cache Chroma's Linux ONNX model in the image; no Windows cache/index is copied.
RUN uv run --no-sync python scripts/prepare_container_model.py

EXPOSE 8501

HEALTHCHECK --interval=30s --timeout=5s --start-period=180s --retries=3 \
    CMD ["python", "-c", "import urllib.request; r=urllib.request.urlopen('http://127.0.0.1:8501/_stcore/health', timeout=3); raise SystemExit(0 if r.status == 200 else 1)"]

CMD ["python", "scripts/container_init.py"]