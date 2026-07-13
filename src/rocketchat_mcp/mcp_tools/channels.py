"""Channel and group tools (read-only)."""

from __future__ import annotations

from typing import Annotated

from fastmcp import FastMCP
from mcp.types import ToolAnnotations
from pydantic import Field

from ._common import Json, govern, service

_RO = ToolAnnotations(readOnlyHint=True)


def register(mcp: FastMCP, *, read_only: bool = False) -> None:
    @mcp.tool(annotations=_RO, tags={"read"})
    async def list_channels(
        count: Annotated[int, Field(ge=1, le=100)] = 100,
        offset: Annotated[int, Field(ge=0)] = 0,
        query: str | None = None,
    ) -> Json:
        """List public channels. Optional `query` filters by name substring."""
        return await govern(
            name="list_channels", run=lambda: service().list_channels(count, offset, query)
        )

    @mcp.tool(annotations=_RO, tags={"read"})
    async def list_joined_channels(
        count: Annotated[int, Field(ge=1, le=100)] = 100,
        offset: Annotated[int, Field(ge=0)] = 0,
    ) -> Json:
        """List channels the authenticated user has joined."""
        return await govern(
            name="list_joined_channels",
            run=lambda: service().list_joined_channels(count, offset),
        )

    @mcp.tool(annotations=_RO, tags={"read"})
    async def get_channel_info(channel: str) -> Json:
        """Get details for a channel or private group by name or ID."""
        return await govern(
            name="get_channel_info", run=lambda: service().get_channel_info(channel)
        )

    @mcp.tool(annotations=_RO, tags={"read"})
    async def list_groups(
        count: Annotated[int, Field(ge=1, le=100)] = 100,
        offset: Annotated[int, Field(ge=0)] = 0,
    ) -> Json:
        """List private groups the authenticated user belongs to."""
        return await govern(name="list_groups", run=lambda: service().list_groups(count, offset))

    @mcp.tool(annotations=_RO, tags={"read"})
    async def get_channel_members(
        channel: str,
        count: Annotated[int, Field(ge=1, le=100)] = 100,
        offset: Annotated[int, Field(ge=0)] = 0,
    ) -> Json:
        """List members of a channel or private group."""
        return await govern(
            name="get_channel_members",
            run=lambda: service().get_channel_members(channel, count, offset),
        )
