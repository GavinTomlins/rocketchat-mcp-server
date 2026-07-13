"""FastMCP tool-call middleware: structured logging, metrics, tracing span."""

from __future__ import annotations

import time

from fastmcp.server.middleware import Middleware, MiddlewareContext

from ..logging import get_logger
from . import metrics, tracing

log = get_logger("rocketchat_mcp.middleware")


class ToolObservabilityMiddleware(Middleware):
    """One log line + metric + span per tool call (the per-tool seam)."""

    async def on_call_tool(self, context: MiddlewareContext, call_next):  # type: ignore[no-untyped-def]
        tool = getattr(context.message, "name", "unknown")
        start = time.perf_counter()
        outcome = "ok"
        try:
            with tracing.span("tool.call", tool=tool):
                return await call_next(context)
        except Exception:
            outcome = "error"
            raise
        finally:
            elapsed = time.perf_counter() - start
            metrics.record(tool, outcome, elapsed)
            log.info(
                "tool_call",
                tool=tool,
                outcome=outcome,
                duration_ms=round(elapsed * 1000, 2),
            )
