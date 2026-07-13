"""ASGI composition and the bearer-token gateway (HTTP transport only)."""

from __future__ import annotations

from fastmcp import FastMCP
from starlette.applications import Starlette
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from .config import Settings
from .logging import get_logger

log = get_logger("rocketchat_mcp.gateway")

# Paths that bypass the gateway (liveness/readiness/metrics for infra probes).
_PUBLIC_PREFIXES = ("/healthz", "/readyz", "/metrics")


class GatewayMiddleware(BaseHTTPMiddleware):
    """Bearer-token → principal auth on the HTTP faces (finding S1 / §5.6)."""

    def __init__(self, app: Starlette, settings: Settings) -> None:
        super().__init__(app)
        self._settings = settings

    async def dispatch(self, request: Request, call_next):  # type: ignore[no-untyped-def]
        if request.url.path.startswith(_PUBLIC_PREFIXES):
            return await call_next(request)

        header = request.headers.get("Authorization", "")
        token = header[7:].strip() if header.lower().startswith("bearer ") else None
        principal = self._settings.resolve_principal(token)
        if principal is None:
            log.info("gateway_denied", path=request.url.path)
            return JSONResponse({"error": "unauthorized"}, status_code=401)
        request.scope["principal"] = principal
        return await call_next(request)


def build_http_app(mcp: FastMCP, settings: Settings) -> Starlette:
    """Return the Streamable-HTTP ASGI app with the gateway applied."""
    app: Starlette = mcp.http_app(path="/mcp")
    app.add_middleware(GatewayMiddleware, settings=settings)  # type: ignore[arg-type]
    return app
