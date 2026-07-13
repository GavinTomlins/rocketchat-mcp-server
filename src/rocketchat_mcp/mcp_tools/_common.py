"""Shared helpers for tool modules: governance guards, audit, error rendering."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from fastmcp import Context

from ..deps import get_service, get_settings_runtime
from ..errors import ReadOnlyError, RocketChatError
from ..logging import get_logger
from ..services import RocketChatService

log = get_logger("rocketchat_mcp.tools")

Json = dict[str, Any]

# Tools that mutate Rocket.Chat state. ``mark_as_read`` is included here
# deliberately (finding S8 / D7 — the Go server left it unguarded).
WRITE_TOOLS: set[str] = {
    "send_message",
    "send_dm",
    "reply_to_thread",
    "add_reaction",
    "send_file",
    "edit_message",
    "delete_message",
    "pin_message",
    "unpin_message",
    "mark_as_read",
}

# Consequential writes that route through the HITL approval gate when enabled.
APPROVAL_TOOLS: set[str] = {"send_message", "send_dm", "delete_message", "edit_message"}


def service() -> RocketChatService:
    return get_service()


def render_error(exc: Exception) -> Json:
    if isinstance(exc, RocketChatError):
        return exc.to_dict()
    return {"error": str(exc), "hint": "Unexpected error.", "code": "INTERNAL_ERROR"}


async def _elicit_approval(ctx: Context, summary: str) -> bool:
    try:
        result = await ctx.elicit(
            message=f"Approve this Rocket.Chat write?\n\n{summary}",
            response_type=None,
        )
    except Exception:  # client cannot elicit → deny by policy (fail-closed)
        log.warning("approval_elicit_unavailable", summary=summary)
        return False
    return getattr(result, "action", None) == "accept"


def audit(tool_name: str, ctx: Context | None, **fields: Any) -> None:
    principal = getattr(getattr(ctx, "session", None), "principal", None) if ctx else None
    log.info("audit", tool=tool_name, principal=principal or "unknown", **fields)


async def govern(
    *,
    name: str,
    run: Callable[[], Awaitable[Json]],
    ctx: Context | None = None,
    write: bool = False,
    summary: str = "",
    audit_fields: Json | None = None,
) -> Json:
    """Single choke point for every tool: read-only guard, HITL approval,
    execution, audit, and error rendering."""
    try:
        if write:
            settings = get_settings_runtime()
            if settings.read_only:
                raise ReadOnlyError()
            if settings.approve_writes and name in APPROVAL_TOOLS and ctx is not None:
                if not await _elicit_approval(ctx, summary or name):
                    raise RocketChatError(
                        f"write '{name}' was not approved",
                        hint="A human declined or approval could not be obtained.",
                    )
        result = await run()
        if write:
            audit(name, ctx, outcome="ok", **(audit_fields or {}))
        return result
    except Exception as exc:
        if write:
            audit(name, ctx, outcome="error", error=type(exc).__name__)
        log.info("tool_error", tool=name, error=type(exc).__name__)
        return render_error(exc)
