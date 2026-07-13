"""Tool registration. Each module exposes ``register(mcp, *, read_only)``."""

from __future__ import annotations

from fastmcp import FastMCP

from . import analytics, channels, files, messages, threads, users

_MODULES = (channels, messages, threads, users, files, analytics)


def register_all(mcp: FastMCP, *, read_only: bool = False) -> None:
    for module in _MODULES:
        module.register(mcp, read_only=read_only)


__all__ = ["register_all"]
