"""Per-principal upstream identity (OP#9818)."""

from __future__ import annotations

import httpx
import respx

from rocketchat_mcp.config import Settings
from rocketchat_mcp.identity import reset_principal, set_principal
from rocketchat_mcp.rocketchat import RocketChatClient

from .conftest import API


def _settings(**overrides) -> Settings:
    return Settings(
        _env_file=None,
        url="https://chat.example.com",  # type: ignore[arg-type]
        auth_token="default-tok",
        user_id="default-uid",
        **overrides,
    )


def test_credentials_for_parsing():
    s = _settings(principal_tokens="alice=U1:T1,bob=U2:T2")
    assert s.credentials_for("alice") == ("U1", "T1")
    assert s.credentials_for("bob") == ("U2", "T2")
    assert s.credentials_for("carol") is None
    assert s.credentials_for(None) is None


def test_credentials_for_disabled_by_default():
    assert _settings().credentials_for("alice") is None


@respx.mock
async def test_client_uses_default_headers_without_principal():
    route = respx.get(f"{API}/channels.list").mock(return_value=httpx.Response(200, json={}))
    async with RocketChatClient(_settings()) as client:
        await client.get("/channels.list")
    req = route.calls.last.request
    assert req.headers["X-Auth-Token"] == "default-tok"
    assert req.headers["X-User-Id"] == "default-uid"


@respx.mock
async def test_client_uses_principal_override():
    route = respx.get(f"{API}/channels.list").mock(return_value=httpx.Response(200, json={}))
    settings = _settings(principal_tokens="alice=U1:T1")
    ctx = set_principal("alice")
    try:
        async with RocketChatClient(settings) as client:
            await client.get("/channels.list")
    finally:
        reset_principal(ctx)
    req = route.calls.last.request
    assert req.headers["X-Auth-Token"] == "T1"
    assert req.headers["X-User-Id"] == "U1"


@respx.mock
async def test_unmapped_principal_falls_back_to_default():
    route = respx.get(f"{API}/channels.list").mock(return_value=httpx.Response(200, json={}))
    settings = _settings(principal_tokens="alice=U1:T1")
    ctx = set_principal("stranger")
    try:
        async with RocketChatClient(settings) as client:
            await client.get("/channels.list")
    finally:
        reset_principal(ctx)
    assert route.calls.last.request.headers["X-Auth-Token"] == "default-tok"
