"""Thread, reaction, and pin tools."""

from __future__ import annotations

from typing import Annotated

from fastmcp import Context, FastMCP
from mcp.types import ToolAnnotations
from pydantic import Field

from ._common import Json, govern, service

_RO = ToolAnnotations(readOnlyHint=True)
_WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=False)


def register(mcp: FastMCP, *, read_only: bool = False) -> None:
    @mcp.tool(annotations=_RO, tags={"read"})
    async def get_thread_messages(
        thread_id: str,
        count: Annotated[int, Field(ge=1, le=200)] = 50,
        compact: bool = False,
    ) -> Json:
        """Get the replies in a thread."""
        return await govern(
            name="get_thread_messages",
            run=lambda: service().get_thread_messages(thread_id, count, compact),
        )

    @mcp.tool(annotations=_RO, tags={"read"})
    async def get_pinned_messages(
        channel: str,
        count: Annotated[int, Field(ge=1, le=200)] = 50,
        offset: Annotated[int, Field(ge=0)] = 0,
        compact: bool = False,
    ) -> Json:
        """Get pinned messages in a channel."""
        return await govern(
            name="get_pinned_messages",
            run=lambda: service().get_pinned_messages(channel, count, offset, compact),
        )

    if read_only:
        return

    @mcp.tool(annotations=_WRITE, tags={"write"})
    async def reply_to_thread(
        thread_id: str, text: str, ctx: Context, channel: str | None = None
    ) -> Json:
        """Reply into a thread. `channel` is auto-resolved from the parent if omitted."""
        return await govern(
            name="reply_to_thread",
            ctx=ctx,
            write=True,
            summary=f"reply to thread {thread_id}: {text[:80]}",
            audit_fields={"thread_id": thread_id},
            run=lambda: service().reply_to_thread(thread_id, text, channel),
        )

    @mcp.tool(annotations=_WRITE, tags={"write"})
    async def add_reaction(message_id: str, emoji: str, ctx: Context) -> Json:
        """Add an emoji reaction to a message (e.g. `:thumbsup:`)."""
        return await govern(
            name="add_reaction",
            ctx=ctx,
            write=True,
            summary=f"react {emoji} to {message_id}",
            audit_fields={"message_id": message_id},
            run=lambda: service().add_reaction(message_id, emoji),
        )

    @mcp.tool(annotations=_WRITE, tags={"write"})
    async def pin_message(message_id: str, ctx: Context) -> Json:
        """Pin a message."""
        return await govern(
            name="pin_message",
            ctx=ctx,
            write=True,
            summary=f"pin {message_id}",
            audit_fields={"message_id": message_id},
            run=lambda: service().pin_message(message_id),
        )

    @mcp.tool(annotations=_WRITE, tags={"write"})
    async def unpin_message(message_id: str, ctx: Context) -> Json:
        """Unpin a message."""
        return await govern(
            name="unpin_message",
            ctx=ctx,
            write=True,
            summary=f"unpin {message_id}",
            audit_fields={"message_id": message_id},
            run=lambda: service().unpin_message(message_id),
        )
