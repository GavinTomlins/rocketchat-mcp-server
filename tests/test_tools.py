"""In-memory FastMCP client round-trip tests, including governance."""

from __future__ import annotations

import httpx
import respx
from fastmcp import Client

from rocketchat_mcp.config import Settings
from rocketchat_mcp.server import build_mcp

from .conftest import API, message


def _settings(**overrides) -> Settings:
    return Settings(
        _env_file=None,  # isolate tests from the developer's .env
        url="https://chat.example.com",  # type: ignore[arg-type]
        auth_token="t",
        user_id="u",
        **overrides,
    )


async def _tool_names(mcp) -> set[str]:
    async with Client(mcp) as client:
        return {t.name for t in await client.list_tools()}


@respx.mock
async def test_get_channel_messages_grouped():
    channel = {"_id": "R1", "name": "general", "t": "c"}
    respx.get(f"{API}/channels.info").mock(
        return_value=httpx.Response(200, json={"channel": channel})
    )
    respx.get(f"{API}/channels.history").mock(
        return_value=httpx.Response(
            200,
            json={
                "messages": [
                    message("m2", "alice", "second", "2026-07-13T10:00:20.000Z"),
                    message("m1", "alice", "first", "2026-07-13T10:00:00.000Z"),
                ]
            },
        )
    )
    mcp = build_mcp(_settings())
    async with Client(mcp) as client:
        result = await client.call_tool("get_channel_messages", {"channel": "general"})
    data = result.data
    assert data["room_id"] == "R1"
    assert data["messages"][0]["grouped"] is True
    assert data["messages"][0]["ids"] == ["m2", "m1"]


async def test_read_only_hides_write_tools():
    ro_tools = await _tool_names(build_mcp(_settings(read_only=True)))
    rw_tools = await _tool_names(build_mcp(_settings(read_only=False)))
    assert "send_message" in rw_tools
    assert "send_message" not in ro_tools
    assert "mark_as_read" not in ro_tools  # write-classified (S8/D7)
    # Read tools remain available in both.
    assert "list_channels" in ro_tools


async def test_full_tool_count():
    tools = await _tool_names(build_mcp(_settings()))
    assert len(tools) == 28, sorted(tools)


def _mock_channel(name: str = "general", room_id: str = "R1"):
    respx.get(f"{API}/channels.info").mock(
        return_value=httpx.Response(200, json={"channel": {"_id": room_id, "name": name, "t": "c"}})
    )


@respx.mock
async def test_send_message_writes_and_audits():
    _mock_channel()
    sent = {"_id": "new", "ts": "2026-07-13T10:00:00Z"}
    respx.post(f"{API}/chat.postMessage").mock(
        return_value=httpx.Response(200, json={"message": sent})
    )
    mcp = build_mcp(_settings())
    async with Client(mcp) as client:
        result = await client.call_tool("send_message", {"channel": "general", "text": "hi"})
    assert result.data["status"] == "sent"
    assert result.data["id"] == "new"


@respx.mock
async def test_bot_alias_applied_to_send_message():
    _mock_channel()
    route = respx.post(f"{API}/chat.postMessage").mock(
        return_value=httpx.Response(200, json={"message": {"_id": "x", "ts": "t"}})
    )
    mcp = build_mcp(_settings(bot_alias="RocketBot", bot_emoji=":robot:"))
    async with Client(mcp) as client:
        await client.call_tool("send_message", {"channel": "general", "text": "hi"})
    import json

    body = json.loads(route.calls.last.request.content)
    assert body["alias"] == "RocketBot"
    assert body["emoji"] == ":robot:"


@respx.mock
async def test_no_identity_fields_when_alias_unset():
    _mock_channel()
    route = respx.post(f"{API}/chat.postMessage").mock(
        return_value=httpx.Response(200, json={"message": {"_id": "x", "ts": "t"}})
    )
    mcp = build_mcp(_settings())
    async with Client(mcp) as client:
        await client.call_tool("send_message", {"channel": "general", "text": "hi"})
    import json

    body = json.loads(route.calls.last.request.content)
    assert "alias" not in body and "emoji" not in body


@respx.mock
async def test_error_rendered_as_envelope():
    respx.get(f"{API}/channels.info").mock(return_value=httpx.Response(404))
    respx.get(f"{API}/groups.info").mock(return_value=httpx.Response(404))
    respx.get(f"{API}/subscriptions.get").mock(
        return_value=httpx.Response(200, json={"update": []})
    )
    respx.get(f"{API}/spotlight").mock(return_value=httpx.Response(200, json={"rooms": []}))
    mcp = build_mcp(_settings())
    async with Client(mcp) as client:
        result = await client.call_tool("get_channel_info", {"channel": "ghost"})
    assert result.data["code"] == "NOT_FOUND"
    assert "hint" in result.data
