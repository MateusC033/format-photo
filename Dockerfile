# syntax=docker/dockerfile:1

# FormatPhoto multi-stage container (ADR 0006):
# - dev: core engine, MCP SDK, lint/type/test tools; live-mounted in compose.
# - runtime: minimal runtime image with core engine + local MCP SDK.

FROM python:3.12-slim-bookworm AS base

# libgomp1 is required at runtime by rawpy (LibRaw OpenMP) on Linux.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:0.14.0 /uv /uvx /usr/local/bin/

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_LINK_MODE=copy \
    PATH="/opt/venv/bin:$PATH"

RUN groupadd --system app \
    && useradd --system --gid app --create-home --home-dir /home/app --shell /usr/sbin/nologin app \
    && mkdir -p /app /opt/venv /data/input /data/output /home/app/.cache/format-photo \
    && chown -R app:app /app /opt/venv /data /home/app

WORKDIR /app

COPY --chown=app:app pyproject.toml uv.lock README.md LICENSE NOTICE ./
COPY --chown=app:app src ./src


FROM base AS dev

RUN uv sync --frozen --extra dev --extra mcp --no-cache \
    && chown -R app:app /opt/venv

COPY --chown=app:app tests ./tests

USER app

HEALTHCHECK --interval=15s --timeout=5s --start-period=5s --retries=3 \
    CMD python -c "import format_photo, PIL, pillow_heif, rawpy, pydantic, mcp"

CMD ["sleep", "infinity"]


FROM base AS runtime

RUN uv sync --frozen --extra mcp --no-cache \
    && chown -R app:app /opt/venv

USER app

HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
    CMD python -c "import format_photo, PIL, pillow_heif, rawpy, pydantic, mcp"

CMD ["python", "-c", "import format_photo; print('FormatPhoto', format_photo.__version__, 'ready')"]
