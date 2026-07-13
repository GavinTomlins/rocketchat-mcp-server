"""Entrypoint: `rocketchat-mcp [--mode http|stdio] [healthcheck]`."""

from __future__ import annotations

import argparse
import sys
import urllib.request
from typing import Any

from pydantic import ValidationError

from .config import Settings, get_settings
from .logging import configure_logging, get_logger


def _healthcheck(port: int) -> int:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=5) as r:
            return 0 if r.status == 200 else 1
    except Exception:
        return 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="rocketchat-mcp")
    parser.add_argument("--mode", choices=["http", "stdio"], default="http")
    parser.add_argument("command", nargs="?", help="'healthcheck' for the Docker probe")
    args = parser.parse_args(argv)

    # Healthcheck must not require full settings (used by the container probe).
    if args.command == "healthcheck":
        import os

        return _healthcheck(int(os.getenv("MCP_PORT", "8000")))

    try:
        settings = get_settings()
    except ValidationError as e:
        # Actionable one-liner instead of a raw pydantic traceback (hosts show
        # "Connection closed" otherwise). Exit 78 = EX_CONFIG.
        missing = ", ".join(str(err["loc"][0]) for err in e.errors())
        print(f"configuration error: missing/invalid {missing}", file=sys.stderr)
        raise SystemExit(78) from e

    configure_logging(level=settings.log_level, json_output=settings.log_json)
    log = get_logger("rocketchat_mcp")

    # Import after logging is configured.
    from .server import build_mcp

    mcp = build_mcp(settings)

    if args.mode == "stdio":
        log.info("starting_stdio")
        mcp.run(transport="stdio", show_banner=False)
        return 0

    from .app import build_http_app

    app = build_http_app(mcp, settings)
    _run_uvicorn(app, settings)
    return 0


def _run_uvicorn(app: Any, settings: Settings) -> None:
    import uvicorn

    # Header/read/idle timeouts mitigate Slowloris (finding S10).
    uvicorn.run(
        app,
        host=settings.host,
        port=settings.port,
        timeout_keep_alive=15,
        log_config=None,
    )


if __name__ == "__main__":
    raise SystemExit(main())
