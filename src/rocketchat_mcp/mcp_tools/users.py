"""User and DM tools."""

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
    async def list_users(
        count: Annotated[int, Field(ge=1, le=100)] = 100,
        offset: Annotated[int, Field(ge=0)] = 0,
        query: str | None = None,
    ) -> Json:
        """List users. Optional `query` filters by name substring."""
        return await govern(
            name="list_users", run=lambda: service().list_users(count, offset, query)
        )

    @mcp.tool(annotations=_RO, tags={"read"})
    async def get_user_info(username: str) -> Json:
        """Get details for a user by username."""
        return await govern(name="get_user_info", run=lambda: service().get_user_info(username))

    @mcp.tool(annotations=_RO, tags={"read"})
    async def list_dms(
        count: Annotated[int, Field(ge=1, le=200)] = 50,
        offset: Annotated[int, Field(ge=0)] = 0,
    ) -> Json:
        """List direct-message conversations."""
        return await govern(name="list_dms", run=lambda: service().list_dms(count, offset))

    if read_only:
        return

    @mcp.tool(annotations=_WRITE, tags={"write"})
    async def send_dm(username: str, text: str, ctx: Context) -> Json:
        """Send a direct message to a user (creates the DM room if needed)."""
        return await govern(
            name="send_dm",
            ctx=ctx,
            write=True,
            summary=f"DM to {username}: {text[:80]}",
            audit_fields={"username": username},
            run=lambda: service().send_dm(username, text),
        )
