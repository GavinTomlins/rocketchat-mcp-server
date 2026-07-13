"""File tools: list, download (content-type aware), upload."""

from __future__ import annotations

import base64
from typing import Annotated, Any

from fastmcp import Context, FastMCP
from fastmcp.utilities.types import Image
from mcp.types import ToolAnnotations
from pydantic import Field

from ._common import Json, govern, render_error, service

_RO = ToolAnnotations(readOnlyHint=True)
_WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=False)


def register(mcp: FastMCP, *, read_only: bool = False) -> None:
    @mcp.tool(annotations=_RO, tags={"read"})
    async def list_room_files(
        channel: str,
        count: Annotated[int, Field(ge=1, le=200)] = 50,
        offset: Annotated[int, Field(ge=0)] = 0,
    ) -> Json:
        """List files shared in a room."""
        return await govern(
            name="list_room_files",
            run=lambda: service().list_room_files(channel, count, offset),
        )

    @mcp.tool(annotations=_RO, tags={"read"})
    async def download_file(url: str) -> Any:
        """Download a file from the configured Rocket.Chat server.

        Returns an image, plain text, or a base64 blob depending on content type.
        Only fetches from the configured server host (SSRF-guarded, 25 MB cap).
        """
        try:
            data, content_type = await service().download_file(url)
        except Exception as exc:
            return render_error(exc)
        if content_type.startswith("image/"):
            return Image(data=data, format=content_type.split("/", 1)[1])
        if content_type.startswith("text/") or content_type in (
            "application/json",
            "application/xml",
        ):
            return {
                "type": "text",
                "content_type": content_type,
                "text": data.decode("utf-8", "replace"),
            }
        return {
            "type": "blob",
            "content_type": content_type or "application/octet-stream",
            "base64": base64.b64encode(data).decode("ascii"),
        }

    if read_only:
        return

    @mcp.tool(annotations=_WRITE, tags={"write"})
    async def send_file(
        channel: str,
        content: str,
        filename: str,
        ctx: Context,
        mime_type: str = "application/octet-stream",
        message: str = "",
    ) -> Json:
        """Upload a base64-encoded file to a room."""
        return await govern(
            name="send_file",
            ctx=ctx,
            write=True,
            summary=f"upload {filename} to {channel}",
            audit_fields={"channel": channel},
            run=lambda: service().send_file(channel, content, filename, mime_type, message),
        )
