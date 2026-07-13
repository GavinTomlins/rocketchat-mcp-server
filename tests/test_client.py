"""Client behaviour: error mapping, room resolution/cache, SSRF guard."""

from __future__ import annotations

import httpx
import pytest
import respx

from rocketchat_mcp.errors import NotFound, RocketChatError, Unauthorized
from rocketchat_mcp.rocketchat import RocketChatClient, RoomResolver

from .conftest import API


@respx.mock
async def test_error_mapping_401(settings):
    respx.get(f"{API}/channels.list").mock(return_value=httpx.Response(401, text="nope"))
    async with RocketChatClient(settings) as client:
        with pytest.raises(Unauthorized):
            await client.get("/channels.list")


@respx.mock
async def test_room_resolution_and_cache(settings):
    channel = {"_id": "R1", "name": "general", "t": "c"}
    route = respx.get(f"{API}/channels.info").mock(
        return_value=httpx.Response(200, json={"channel": channel})
    )
    async with RocketChatClient(settings) as client:
        resolver = RoomResolver(client, ttl_s=999)
        room = await resolver.resolve("#general")
        assert room.room_id == "R1"
        assert room.history_endpoint == "/channels.history"
        # Second call is served from cache (no extra HTTP request).
        again = await resolver.resolve("general")
        assert again.room_id == "R1"
        assert route.call_count == 1


@respx.mock
async def test_room_resolution_falls_back_to_group(settings):
    group = {"_id": "P1", "name": "secret", "t": "p"}
    respx.get(f"{API}/channels.info").mock(return_value=httpx.Response(404, text="nf"))
    respx.get(f"{API}/groups.info").mock(return_value=httpx.Response(200, json={"group": group}))
    async with RocketChatClient(settings) as client:
        resolver = RoomResolver(client, ttl_s=999)
        room = await resolver.resolve("secret")
        assert room.room_type == "p"
        assert room.history_endpoint == "/groups.history"


async def test_download_ssrf_guard_rejects_other_host(settings):
    async with RocketChatClient(settings) as client:
        with pytest.raises(RocketChatError):
            await client.download("https://evil.example.net/file-upload/x/y.png")


@respx.mock
async def test_resolve_unknown_raises_not_found(settings):
    respx.get(f"{API}/channels.info").mock(return_value=httpx.Response(404))
    respx.get(f"{API}/groups.info").mock(return_value=httpx.Response(404))
    async with RocketChatClient(settings) as client:
        resolver = RoomResolver(client, ttl_s=999)
        with pytest.raises(NotFound):
            await resolver.resolve("ghost")
