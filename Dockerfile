# syntax=docker/dockerfile:1.7

# ---- Builder ----
FROM python:3.12-slim AS builder

ENV PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONDONTWRITEBYTECODE=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /build
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --upgrade pip build \
    && pip wheel --no-deps --wheel-dir /wheels .

# ---- Runtime ----
FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    MCP_CI_HOST=0.0.0.0 \
    MCP_CI_PORT=8000 \
    MCP_CI_WORKDIR_ROOT=/workspace

# Create unprivileged user and writable workspace.
RUN useradd --create-home --uid 10001 --shell /usr/sbin/nologin runner \
    && mkdir -p /workspace \
    && chown -R runner:runner /workspace

WORKDIR /app
COPY --from=builder /wheels /wheels
COPY pyproject.toml ./
RUN pip install --no-cache-dir /wheels/*.whl \
    && pip install --no-cache-dir \
        "mcp[cli]>=1.27.0" \
        "uvicorn[standard]>=0.30" \
        "starlette>=0.40" \
        "pydantic>=2.7" \
        "jupyter_client>=8.6" \
        "ipykernel>=6.29"

USER runner
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request, sys; \
sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=3).status == 200 else 1)"

CMD ["mcp-code-interpreter"]
