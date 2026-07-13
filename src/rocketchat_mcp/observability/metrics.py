"""Optional Prometheus metrics — import-safe no-ops when prometheus_client absent."""

from __future__ import annotations

from typing import Any

try:
    from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

    _ENABLED = True
    _CALLS = Counter("rocketchat_mcp_tool_calls_total", "Tool calls", ["tool", "outcome"])
    _LATENCY = Histogram("rocketchat_mcp_tool_latency_seconds", "Tool latency", ["tool"])
except ImportError:  # pragma: no cover - optional dependency
    _ENABLED = False
    CONTENT_TYPE_LATEST = "text/plain"


def record(tool: str, outcome: str, latency_s: float) -> None:
    if _ENABLED:
        _CALLS.labels(tool=tool, outcome=outcome).inc()
        _LATENCY.labels(tool=tool).observe(latency_s)


def render() -> tuple[bytes, str]:
    if _ENABLED:
        return generate_latest(), CONTENT_TYPE_LATEST
    return b"# prometheus_client not installed\n", "text/plain"


def enabled() -> bool:
    return _ENABLED


def __getattr__(name: str) -> Any:  # keep mypy/imports happy for optional names
    raise AttributeError(name)
