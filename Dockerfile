# syntax=docker/dockerfile:1
# Multi-stage build → OCI image that runs identically under Docker and Podman.
FROM ghcr.io/astral-sh/uv:python3.11-bookworm-slim AS builder

WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy

COPY pyproject.toml README.md ./
COPY src ./src
RUN uv pip install --system --no-cache ".[metrics]"

FROM python:3.11-slim AS runtime

# Non-root user (finding S4 / H1). Rootless-friendly: no privileged ports.
RUN useradd --uid 10001 --create-home --shell /usr/sbin/nologin appuser
COPY --from=builder /usr/local/lib/python3.11/site-packages /usr/local/lib/python3.11/site-packages
COPY --from=builder /usr/local/bin /usr/local/bin
COPY --from=builder /app/src /app/src

WORKDIR /app
ENV PYTHONPATH=/app/src MCP_PORT=8000
USER 10001:10001
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
    CMD ["python", "-m", "rocketchat_mcp", "healthcheck"]

ENTRYPOINT ["python", "-m", "rocketchat_mcp"]
CMD ["--mode", "http"]
