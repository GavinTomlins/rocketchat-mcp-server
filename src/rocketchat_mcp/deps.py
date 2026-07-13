"""Process-wide runtime singletons, set from the server lifespan / entrypoint."""

from __future__ import annotations

from dataclasses import dataclass

from .config import Settings
from .rocketchat import RocketChatClient, RoomResolver
from .services import RocketChatService


@dataclass
class Runtime:
    settings: Settings
    client: RocketChatClient
    service: RocketChatService


_runtime: Runtime | None = None


def build_runtime(settings: Settings) -> Runtime:
    client = RocketChatClient(settings)
    resolver = RoomResolver(client, ttl_s=settings.room_cache_ttl_s)
    service = RocketChatService(settings, client, resolver)
    return Runtime(settings=settings, client=client, service=service)


def set_runtime(runtime: Runtime) -> None:
    global _runtime
    _runtime = runtime


def get_runtime() -> Runtime:
    if _runtime is None:
        raise RuntimeError("runtime not initialised")
    return _runtime


def get_service() -> RocketChatService:
    return get_runtime().service


def get_settings_runtime() -> Settings:
    return get_runtime().settings
