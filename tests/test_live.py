"""Live-integration tests — exercised against a real Rocket.Chat server.

These are excluded from the normal (mocked) suite. To run them:

    RCMCP_LIVE=1 \\
    ROCKETCHAT_URL=... ROCKETCHAT_AUTH_TOKEN=... ROCKETCHAT_USER_ID=... \\
    RCMCP_TEST_CHANNEL=mcp-test \\
    uv run pytest -m live

They only touch ``RCMCP_TEST_CHANNEL`` (default ``mcp-test``) — never real
channels — and clean up every message they create. The configured account must
be a member of that channel.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator

import pytest
from fastmcp import Client

from rocketchat_mcp.config import Settings, get_settings
from rocketchat_mcp.server import build_mcp

pytestmark = pytest.mark.live

_LIVE = os.getenv("RCMCP_LIVE") == "1"
_TEST_CHANNEL = os.getenv("RCMCP_TEST_CHANNEL", "mcp-test")

_skip = pytest.mark.skipif(not _LIVE, reason="set RCMCP_LIVE=1 to run live integration tests")


@pytest.fixture
async def client() -> AsyncIterator[Client]:
    mcp = build_mcp(get_settings())
    async with Client(mcp) as c:
        yield c


def _ok(data: dict) -> dict:
    assert "error" not in data, data
    return data


def _skip_if_unauthorized(data: dict) -> dict:
    """Some actions (pin, react) need extra permissions the test account may
    lack; treat 'not-authorized' as a skip rather than a failure."""
    if "error" in data and "not-authorized" in str(data.get("error", "")).lower():
        pytest.skip(f"account lacks permission: {data['error'][:80]}")
    return _ok(data)


@_skip
async def test_connectivity_and_tool_count(client: Client) -> None:
    tools = {t.name for t in await client.list_tools()}
    assert "list_channels" in tools
    # Full tool set unless the live deployment is READ_ONLY.
    assert len(tools) in (18, 28)


@_skip
async def test_list_channels_shape(client: Client) -> None:
    data = _ok((await client.call_tool("list_channels", {"count": 5})).data)
    assert "total" in data and isinstance(data["channels"], list)


@_skip
async def test_get_channel_messages_grouped(client: Client) -> None:
    data = _ok(
        (
            await client.call_tool(
                "get_channel_messages", {"channel": _TEST_CHANNEL, "count": 10}
            )
        ).data
    )
    assert data["channel"]
    assert isinstance(data["messages"], list)


@_skip
async def test_write_lifecycle(client: Client) -> None:
    """send -> edit -> delete, with cleanup on the test channel."""
    sent = _ok(
        (
            await client.call_tool(
                "send_message",
                {"channel": _TEST_CHANNEL, "text": "live-test: created (please ignore)"},
            )
        ).data
    )
    msg_id, room_id = sent["id"], sent["room_id"]
    try:
        edited = _ok(
            (
                await client.call_tool(
                    "edit_message",
                    {"room_id": room_id, "message_id": msg_id, "text": "live-test: edited"},
                )
            ).data
        )
        assert edited["status"] == "edited"
    finally:
        deleted = _ok(
            (
                await client.call_tool(
                    "delete_message", {"room_id": room_id, "message_id": msg_id}
                )
            ).data
        )
        assert deleted["status"] == "deleted"


@_skip
async def test_pin_and_react_lifecycle(client: Client) -> None:
    """pin/unpin/react need extra permissions — skip when the account lacks them."""
    sent = _ok(
        (
            await client.call_tool(
                "send_message", {"channel": _TEST_CHANNEL, "text": "live-test: pin/react"}
            )
        ).data
    )
    msg_id, room_id = sent["id"], sent["room_id"]
    try:
        pinned = _skip_if_unauthorized(
            (await client.call_tool("pin_message", {"message_id": msg_id})).data
        )
        assert pinned["status"] == "pinned"
        _ok((await client.call_tool("unpin_message", {"message_id": msg_id})).data)
        reacted = _skip_if_unauthorized(
            (
                await client.call_tool(
                    "add_reaction", {"message_id": msg_id, "emoji": ":white_check_mark:"}
                )
            ).data
        )
        assert reacted["status"] == "reacted"
    finally:
        _ok(
            (
                await client.call_tool(
                    "delete_message", {"room_id": room_id, "message_id": msg_id}
                )
            ).data
        )


@_skip
async def test_thread_reply_and_cleanup(client: Client) -> None:
    parent = _ok(
        (
            await client.call_tool(
                "send_message", {"channel": _TEST_CHANNEL, "text": "live-test: thread parent"}
            )
        ).data
    )
    pid, room_id = parent["id"], parent["room_id"]
    try:
        reply = _ok(
            (
                await client.call_tool(
                    "reply_to_thread",
                    {"thread_id": pid, "text": "live-test: reply", "channel": _TEST_CHANNEL},
                )
            ).data
        )
        assert reply["status"] == "sent"
        await client.call_tool(
            "delete_message", {"room_id": room_id, "message_id": reply["id"]}
        )
    finally:
        await client.call_tool("delete_message", {"room_id": room_id, "message_id": pid})


@_skip
async def test_read_only_hides_writes_live() -> None:
    ro = Settings(  # type: ignore[call-arg]
        _env_file=None,
        url=get_settings().url,
        auth_token=get_settings().auth_token,
        user_id=get_settings().user_id,
        read_only=True,
    )
    async with Client(build_mcp(ro)) as c:
        tools = {t.name for t in await c.list_tools()}
    assert "send_message" not in tools
    assert "list_channels" in tools
