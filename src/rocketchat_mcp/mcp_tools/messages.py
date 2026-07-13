"""Message tools: history, search, context (read) and send/edit/delete (write)."""

from __future__ import annotations

from typing import Annotated

from fastmcp import Context, FastMCP
from mcp.types import ToolAnnotations
from pydantic import Field

from ._common import Json, govern, service

_RO = ToolAnnotations(readOnlyHint=True)
_DESTRUCTIVE = ToolAnnotations(readOnlyHint=False, destructiveHint=True)
_WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=False)


def register(mcp: FastMCP, *, read_only: bool = False) -> None:
    @mcp.tool(annotations=_RO, tags={"read"})
    async def get_channel_messages(
        channel: str,
        count: Annotated[int, Field(ge=1, le=200)] = 50,
        offset: Annotated[int, Field(ge=0)] = 0,
        group: bool = True,
        expand_threads: bool = False,
        compact: bool = False,
    ) -> Json:
        """Get channel history, newest first.

        `group` merges consecutive same-user messages within 60s (token saver).
        `expand_threads` fetches thread replies. `compact` truncates to id/user/text/ts.
        """
        return await govern(
            name="get_channel_messages",
            run=lambda: service().get_channel_messages(
                channel, count, offset, group, expand_threads, compact
            ),
        )

    @mcp.tool(annotations=_RO, tags={"read"})
    async def search_messages(
        channel: str,
        search_text: str,
        count: Annotated[int, Field(ge=1, le=200)] = 50,
        compact: bool = False,
    ) -> Json:
        """Search for text within a channel."""
        return await govern(
            name="search_messages",
            run=lambda: service().search_messages(channel, search_text, count, compact),
        )

    @mcp.tool(annotations=_RO, tags={"read"})
    async def get_message_context(
        channel: str,
        message_id: str,
        before: Annotated[int, Field(ge=0, le=50)] = 5,
        after: Annotated[int, Field(ge=0, le=50)] = 5,
        compact: bool = False,
    ) -> Json:
        """Get N messages before and after a target message (target flagged is_target)."""
        return await govern(
            name="get_message_context",
            run=lambda: service().get_message_context(channel, message_id, before, after, compact),
        )

    if read_only:
        return

    @mcp.tool(annotations=_WRITE, tags={"write"})
    async def send_message(channel: str, text: str, ctx: Context) -> Json:
        """Post a message to a channel or group."""
        return await govern(
            name="send_message",
            ctx=ctx,
            write=True,
            summary=f"send to {channel}: {text[:80]}",
            audit_fields={"channel": channel},
            run=lambda: service().send_message(channel, text),
        )

    @mcp.tool(annotations=_WRITE, tags={"write"})
    async def edit_message(room_id: str, message_id: str, text: str, ctx: Context) -> Json:
        """Edit an existing message (needs room_id and message_id)."""
        return await govern(
            name="edit_message",
            ctx=ctx,
            write=True,
            summary=f"edit {message_id} in {room_id}",
            audit_fields={"room_id": room_id, "message_id": message_id},
            run=lambda: service().edit_message(room_id, message_id, text),
        )

    @mcp.tool(annotations=_DESTRUCTIVE, tags={"write"})
    async def delete_message(room_id: str, message_id: str, ctx: Context) -> Json:
        """Delete a message (needs room_id and message_id). Destructive."""
        return await govern(
            name="delete_message",
            ctx=ctx,
            write=True,
            summary=f"delete {message_id} in {room_id}",
            audit_fields={"room_id": room_id, "message_id": message_id},
            run=lambda: service().delete_message(room_id, message_id),
        )
