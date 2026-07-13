"""Analytics tools: digest, mentions, unread, mark-as-read."""

from __future__ import annotations

from typing import Annotated

from fastmcp import Context, FastMCP
from mcp.types import ToolAnnotations
from pydantic import Field

from ._common import Json, govern, service

_RO = ToolAnnotations(readOnlyHint=True)
_WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True)


def register(mcp: FastMCP, *, read_only: bool = False) -> None:
    @mcp.tool(annotations=_RO, tags={"read"})
    async def get_channel_digest(
        channel: str, hours: Annotated[int, Field(ge=1, le=168)] = 24
    ) -> Json:
        """Summarise channel activity over the last N hours (active users, threads, files)."""
        return await govern(
            name="get_channel_digest",
            run=lambda: service().get_channel_digest(channel, hours),
        )

    @mcp.tool(annotations=_RO, tags={"read"})
    async def get_mentions(
        channel: str,
        count: Annotated[int, Field(ge=1, le=200)] = 50,
        offset: Annotated[int, Field(ge=0)] = 0,
        compact: bool = False,
    ) -> Json:
        """Get messages that mention the authenticated user in a channel."""
        return await govern(
            name="get_mentions",
            run=lambda: service().get_mentions(channel, count, offset, compact),
        )

    @mcp.tool(annotations=_RO, tags={"read"})
    async def get_unread_channels() -> Json:
        """List channels with unread messages, sorted by unread count descending."""
        return await govern(name="get_unread_channels", run=lambda: service().get_unread_channels())

    if read_only:
        return

    # mark_as_read mutates server state (clears the unread counter), so unlike the
    # Go server it is a guarded write tool (finding S8 / D7).
    @mcp.tool(annotations=_WRITE, tags={"write"})
    async def mark_as_read(channel: str, ctx: Context) -> Json:
        """Mark all messages in a channel as read (clears the unread counter)."""
        return await govern(
            name="mark_as_read",
            ctx=ctx,
            write=True,
            summary=f"mark {channel} read",
            audit_fields={"channel": channel},
            run=lambda: service().mark_as_read(channel),
        )
