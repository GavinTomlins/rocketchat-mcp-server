"""Runtime configuration, loaded from the environment via pydantic-settings.

Env-var compatibility with the Go server (``rocketchat-mcp-go``) is preserved:
``ROCKETCHAT_URL``, ``ROCKETCHAT_AUTH_TOKEN``, ``ROCKETCHAT_USER_ID``,
``READ_ONLY`` and ``MCP_PORT`` keep their original names. New settings use the
``RCMCP_`` prefix.
"""

from __future__ import annotations

import hmac
from functools import lru_cache
from pathlib import Path

from pydantic import Field, HttpUrl, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def _find_env_file() -> str | None:
    """Locate a .env file independent of the current working directory.

    Hosts launch MCP servers from arbitrary directories (S6 / openproject-gt
    lesson), so search the project root and cwd rather than trusting ``.``.
    """
    candidates = [
        Path.cwd() / ".env",
        Path(__file__).resolve().parents[2] / ".env",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return None


class Settings(BaseSettings):
    """All server configuration."""

    model_config = SettingsConfigDict(
        env_file=_find_env_file(),
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    # --- Rocket.Chat connection (Go-compatible names) ---
    url: HttpUrl = Field(validation_alias="ROCKETCHAT_URL")
    auth_token: str = Field(validation_alias="ROCKETCHAT_AUTH_TOKEN")
    user_id: str = Field(validation_alias="ROCKETCHAT_USER_ID")

    # --- Governance ---
    read_only: bool = Field(default=False, validation_alias="READ_ONLY")
    approve_writes: bool = Field(default=False, validation_alias="RCMCP_APPROVE_WRITES")

    # --- Bot identity (message display) ---
    # When set, posted messages display this name instead of the account's name
    # (the account still owns the message). Optional avatar via emoji or URL.
    bot_alias: str = Field(default="", validation_alias="RCMCP_BOT_ALIAS")
    bot_emoji: str = Field(default="", validation_alias="RCMCP_BOT_EMOJI")
    bot_avatar_url: str = Field(default="", validation_alias="RCMCP_BOT_AVATAR_URL")

    # --- Transport / server ---
    port: int = Field(default=8000, validation_alias="MCP_PORT")
    host: str = Field(default="0.0.0.0", validation_alias="RCMCP_HOST")

    # --- HTTP client tuning ---
    request_timeout_s: float = Field(default=30.0, validation_alias="RCMCP_REQUEST_TIMEOUT_S")
    max_download_bytes: int = Field(
        default=25 * 1024 * 1024, validation_alias="RCMCP_MAX_DOWNLOAD_BYTES"
    )
    room_cache_ttl_s: float = Field(default=900.0, validation_alias="RCMCP_ROOM_CACHE_TTL_S")

    # --- Result shaping ---
    max_result_items: int = Field(default=200, validation_alias="RCMCP_MAX_RESULT_ITEMS")
    group_window_s: int = Field(default=60, validation_alias="RCMCP_GROUP_WINDOW_S")
    compact_truncate: int = Field(default=200, validation_alias="RCMCP_COMPACT_TRUNCATE")

    # --- Gateway auth (HTTP transport only) ---
    # Format: "token1:principal1,token2:principal2"
    gateway_tokens: str = Field(default="", validation_alias="RCMCP_GATEWAY_TOKENS")

    # Per-principal upstream identity (multi-tenant, opt-in). Maps a gateway
    # principal to its own Rocket.Chat user id + token so actions are attributed
    # to the real caller. Format: "principal=userId:authToken,principal2=..."
    principal_tokens: str = Field(default="", validation_alias="RCMCP_PRINCIPAL_TOKENS")

    # --- Observability ---
    log_level: str = Field(default="INFO", validation_alias="RCMCP_LOG_LEVEL")
    log_json: bool = Field(default=True, validation_alias="RCMCP_LOG_JSON")
    enable_metrics: bool = Field(default=True, validation_alias="RCMCP_ENABLE_METRICS")

    @field_validator("url")
    @classmethod
    def _validate_scheme(cls, v: HttpUrl) -> HttpUrl:
        if v.scheme not in ("http", "https"):
            raise ValueError("ROCKETCHAT_URL must be http or https")
        return v

    @property
    def base_url(self) -> str:
        """Server base URL with any trailing slash stripped."""
        return str(self.url).rstrip("/")

    @property
    def api_base(self) -> str:
        return f"{self.base_url}/api/v1"

    def credentials_for(self, principal: str | None) -> tuple[str, str] | None:
        """Return ``(user_id, auth_token)`` for a principal, or None to use the
        default account. Opt-in via ``RCMCP_PRINCIPAL_TOKENS``."""
        if not self.principal_tokens or not principal:
            return None
        for pair in self.principal_tokens.split(","):
            name, _, creds = pair.partition("=")
            if name.strip() == principal:
                user_id, _, token = creds.partition(":")
                if user_id.strip() and token.strip():
                    return user_id.strip(), token.strip()
        return None

    def resolve_principal(self, token: str | None) -> str | None:
        """Constant-time match of a bearer token to a principal name."""
        if not self.gateway_tokens:
            return "anonymous"
        if not token:
            return None
        for pair in self.gateway_tokens.split(","):
            known, _, principal = pair.partition(":")
            if known and hmac.compare_digest(known.strip(), token):
                return principal.strip() or "authenticated"
        return None


@lru_cache
def get_settings() -> Settings:
    return Settings()
