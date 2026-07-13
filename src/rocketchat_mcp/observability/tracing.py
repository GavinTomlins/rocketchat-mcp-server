"""Optional OpenTelemetry tracing — no-ops when the `otel` extra is absent."""

from __future__ import annotations

import contextlib
from collections.abc import Iterator
from typing import Any

try:
    from opentelemetry import trace

    _tracer: Any = trace.get_tracer("rocketchat_mcp")
    _ENABLED = True
except ImportError:  # pragma: no cover - optional dependency
    _tracer = None
    _ENABLED = False


def enabled() -> bool:
    return _ENABLED


@contextlib.contextmanager
def span(name: str, **attributes: Any) -> Iterator[None]:
    if not _ENABLED:
        yield
        return
    with _tracer.start_as_current_span(name) as s:  # pragma: no cover
        for k, v in attributes.items():
            s.set_attribute(k, v)
        yield


def instrument_httpx() -> None:  # pragma: no cover - optional
    if not _ENABLED:
        return
    with contextlib.suppress(ImportError):
        from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor

        HTTPXClientInstrumentor().instrument()
