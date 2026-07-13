"""Typed error hierarchy and agent-legible rendering.

Every tool failure is rendered as ``{"error", "hint", "code"}`` (redmine
convention) with secrets scrubbed before egress (finding S9).
"""

from __future__ import annotations

import re
from typing import Any

# Ordered scrub table applied to every message before it reaches the model/logs.
_SCRUB_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(X-Auth-Token['\":=\s]+)[A-Za-z0-9_\-]+", re.I), r"\1***"),
    (re.compile(r"(X-User-Id['\":=\s]+)[A-Za-z0-9_\-]+", re.I), r"\1***"),
    (re.compile(r"(Authorization['\":=\s]+Bearer\s+)[A-Za-z0-9._\-]+", re.I), r"\1***"),
    (re.compile(r"(auth[_-]?token['\"=:\s]+)[A-Za-z0-9._\-]{8,}", re.I), r"\1***"),
]


def scrub(message: str) -> str:
    for pattern, repl in _SCRUB_PATTERNS:
        message = pattern.sub(repl, message)
    return message


class RocketChatError(Exception):
    """Base class for all upstream/client errors."""

    code = "ROCKETCHAT_ERROR"
    hint = "Check the request parameters and try again."

    def __init__(self, message: str, *, hint: str | None = None) -> None:
        super().__init__(scrub(message))
        if hint is not None:
            self.hint = hint

    def to_dict(self) -> dict[str, Any]:
        return {"error": scrub(str(self)), "hint": self.hint, "code": self.code}


class Unauthorized(RocketChatError):
    code = "UNAUTHORIZED"
    hint = "Check ROCKETCHAT_AUTH_TOKEN and ROCKETCHAT_USER_ID."


class Forbidden(RocketChatError):
    code = "FORBIDDEN"
    hint = "The configured user lacks permission for this operation."


class NotFound(RocketChatError):
    code = "NOT_FOUND"
    hint = "The channel, message, or resource does not exist or is not visible to this user."


class RateLimited(RocketChatError):
    code = "RATE_LIMITED"
    hint = "Rocket.Chat is rate-limiting requests; retry after a short delay."

    def __init__(self, message: str, *, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class RCTimeout(RocketChatError):
    code = "TIMEOUT"
    hint = "The Rocket.Chat server did not respond in time; try again."


class ReadOnlyError(RocketChatError):
    code = "READ_ONLY"
    hint = "This deployment runs in READ_ONLY mode; write operations are disabled."

    def __init__(self) -> None:
        super().__init__("read-only mode: write operations are disabled")


class ValidationError(RocketChatError):
    code = "INVALID_ARGUMENTS"
    hint = "One or more arguments were invalid; see the error for the offending field."


def from_status(
    status: int, endpoint: str, body: str = "", retry_after: float | None = None
) -> RocketChatError:
    """Map an HTTP status code (and Rocket.Chat error body) to a typed error.

    Rocket.Chat returns HTTP 400 — not 404 — for a missing room
    (``error-room-not-found`` / ``invalid-channel``), so those bodies are
    mapped to :class:`NotFound` regardless of status. This lets the room
    resolver fall through from channels to groups correctly.
    """
    detail = f"{endpoint}: {body}".strip().rstrip(":").strip()
    lowered = body.lower()
    if status == 401:
        return Unauthorized(f"unauthorized - {detail}")
    if status == 403:
        return Forbidden(f"forbidden: {detail}")
    if status == 429:
        return RateLimited(f"rate limited: {detail}", retry_after=retry_after)
    if status == 404 or "room-not-found" in lowered or "invalid-channel" in lowered:
        return NotFound(f"not found: {detail}")
    return RocketChatError(f"HTTP {status}: {detail}")
