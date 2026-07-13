"""Pooled async Rocket.Chat REST client.

One ``httpx.AsyncClient`` per process. Idempotent reads are retried with
exponential jitter; writes are never retried (duplicate-message safety, D3).
429 ``Retry-After`` is honoured (finding S4 / D4).
"""

from __future__ import annotations

from types import TracebackType
from typing import Any, cast
from urllib.parse import urlparse

import httpx
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential_jitter,
)

from ..config import Settings
from ..errors import RateLimited, RCTimeout, RocketChatError, from_status
from ..identity import get_principal
from ..logging import get_logger

log = get_logger(__name__)

_RETRYABLE = (RateLimited, RCTimeout, httpx.TransportError)


class RocketChatClient:
    """Thin typed wrapper over the Rocket.Chat REST API."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._client: httpx.AsyncClient | None = None

    # --- lifecycle ---
    def open(self) -> None:
        if self._client is not None:
            return
        # NB: no default Content-Type so multipart uploads set their own boundary.
        self._client = httpx.AsyncClient(
            base_url=self._settings.api_base,
            headers={
                "X-Auth-Token": self._settings.auth_token,
                "X-User-Id": self._settings.user_id,
            },
            timeout=self._settings.request_timeout_s,
        )

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def __aenter__(self) -> RocketChatClient:
        self.open()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self.close()

    @property
    def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            raise RuntimeError("client not opened; call open() in the server lifespan")
        return self._client

    def _auth_override(self) -> dict[str, str] | None:
        """Per-principal upstream credentials for this request, if configured
        (OP#9818). Returns None to use the default account's headers."""
        creds = self._settings.credentials_for(get_principal())
        if creds is None:
            return None
        user_id, token = creds
        return {"X-User-Id": user_id, "X-Auth-Token": token}

    # --- core request ---
    def _raise_for_status(self, resp: httpx.Response, endpoint: str) -> None:
        if resp.status_code < 400:
            return
        retry_after = resp.headers.get("Retry-After")
        raise from_status(
            resp.status_code,
            endpoint,
            resp.text[:500],
            retry_after=float(retry_after) if retry_after and retry_after.isdigit() else None,
        )

    @retry(
        retry=retry_if_exception_type(_RETRYABLE),
        stop=stop_after_attempt(3),
        wait=wait_exponential_jitter(initial=1, max=10),
        reraise=True,
    )
    async def get(self, endpoint: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        try:
            resp = await self._http.get(endpoint, params=params, headers=self._auth_override())
        except httpx.TimeoutException as e:
            raise RCTimeout(f"timeout: {endpoint}") from e
        self._raise_for_status(resp, endpoint)
        return cast(dict[str, Any], resp.json())

    async def post(self, endpoint: str, json: dict[str, Any]) -> dict[str, Any]:
        """POST — never retried (writes must not be duplicated)."""
        try:
            resp = await self._http.post(endpoint, json=json, headers=self._auth_override())
        except httpx.TimeoutException as e:
            raise RCTimeout(f"timeout: {endpoint}") from e
        self._raise_for_status(resp, endpoint)
        return cast(dict[str, Any], resp.json())

    async def upload(
        self,
        room_id: str,
        content: bytes,
        filename: str,
        mime_type: str,
        message: str = "",
    ) -> dict[str, Any]:
        """Multipart file upload to ``/rooms.upload/{room_id}``."""
        endpoint = f"/rooms.upload/{room_id}"
        files = {"file": (filename, content, mime_type or "application/octet-stream")}
        data = {"description": message} if message else None
        try:
            resp = await self._http.post(
                endpoint, files=files, data=data, headers=self._auth_override()
            )
        except httpx.TimeoutException as e:
            raise RCTimeout(f"timeout: {endpoint}") from e
        self._raise_for_status(resp, endpoint)
        return cast(dict[str, Any], resp.json())

    async def download(self, file_url: str) -> tuple[bytes, str]:
        """Download a file, enforcing the SSRF host guard and size cap.

        Returns ``(data, content_type)``.
        """
        max_bytes = self._settings.max_download_bytes
        absolute = (
            file_url if file_url.startswith("http") else f"{self._settings.base_url}{file_url}"
        )
        target = urlparse(absolute)
        base = urlparse(self._settings.base_url)
        # SSRF guard: scheme + host + port must match the configured server (S6).
        if (target.scheme, target.hostname, target.port) != (base.scheme, base.hostname, base.port):
            raise RocketChatError(
                f"refusing to download from a different host: {target.hostname}",
                hint="download_file only fetches from the configured Rocket.Chat server.",
            )
        data = bytearray()
        async with self._http.stream("GET", absolute, headers=self._auth_override()) as resp:
            self._raise_for_status(resp, absolute)
            content_type = resp.headers.get("Content-Type", "").split(";")[0].strip()
            async for chunk in resp.aiter_bytes():
                data.extend(chunk)
                if len(data) > max_bytes:
                    raise RocketChatError(
                        f"file exceeds the {max_bytes} byte download cap",
                        hint="Download smaller files or raise RCMCP_MAX_DOWNLOAD_BYTES.",
                    )
        return bytes(data), content_type

    async def ping(self) -> bool:
        """Readiness probe: is Rocket.Chat reachable?"""
        try:
            await self._http.get("/info")
            return True
        except (httpx.HTTPError, RocketChatError):
            return False
