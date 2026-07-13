from __future__ import annotations

import os
from collections.abc import Iterator
from typing import Any

import pytest

# Ensure config validation passes before importing the package.
os.environ.setdefault("ROCKETCHAT_URL", "https://chat.example.com")
os.environ.setdefault("ROCKETCHAT_AUTH_TOKEN", "test-token")
os.environ.setdefault("ROCKETCHAT_USER_ID", "test-user")

from rocketchat_mcp.config import Settings
from rocketchat_mcp.deps import build_runtime, set_runtime


@pytest.fixture
def settings(**overrides: Any) -> Settings:
    return Settings(
        _env_file=None,  # isolate tests from the developer's .env
        url="https://chat.example.com",  # type: ignore[arg-type]
        auth_token="test-token",
        user_id="test-user",
        **overrides,
    )


@pytest.fixture
def runtime(settings: Settings) -> Iterator[None]:
    rt = build_runtime(settings)
    rt.client.open()
    set_runtime(rt)
    yield
    # Client cleanup is best-effort in tests.


API = "https://chat.example.com/api/v1"


def message(_id: str, user: str, text: str, ts: str, **extra: Any) -> dict[str, Any]:
    return {"_id": _id, "u": {"username": user}, "msg": text, "ts": ts, **extra}
