"""Room name→ID resolution with a TTL cache.

Fixes two Go-server defects: the cache never invalidated on rename (S: stale
cache) and history calls assumed public channels only (D6). Resolution records
the room *type* so callers pick the right history endpoint.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

from ..errors import NotFound
from .client import RocketChatClient

# Characters that disqualify a string from being a Mongo ObjectID.
_NON_ID_CHARS = set(" #-_@.")


@dataclass(frozen=True)
class Room:
    room_id: str
    name: str
    room_type: str  # "c" (channel), "p" (private group), "d" (DM)

    @property
    def history_endpoint(self) -> str:
        return {"c": "/channels.history", "p": "/groups.history", "d": "/im.history"}[
            self.room_type
        ]


def _looks_like_object_id(value: str) -> bool:
    return len(value) >= 17 and not (set(value) & _NON_ID_CHARS)


class RoomResolver:
    def __init__(self, client: RocketChatClient, ttl_s: float = 900.0) -> None:
        self._client = client
        self._ttl_s = ttl_s
        self._cache: dict[str, tuple[float, Room]] = {}

    def _cache_get(self, key: str) -> Room | None:
        entry = self._cache.get(key)
        if entry is None:
            return None
        stored_at, room = entry
        if (time.monotonic() - stored_at) > self._ttl_s:
            del self._cache[key]
            return None
        return room

    def _cache_put(self, room: Room) -> None:
        now = time.monotonic()
        self._cache[room.name] = (now, room)
        self._cache[room.room_id] = (now, room)

    async def resolve(self, channel: str) -> Room:
        """Resolve a channel name or ID into a :class:`Room`."""
        raw = channel.lstrip("#")
        cached = self._cache_get(raw)
        if cached is not None:
            return cached

        # Try public channel, then private group.
        for endpoint, room_type, key in (
            ("/channels.info", "c", "channel"),
            ("/groups.info", "p", "group"),
        ):
            param = {"roomId": raw} if _looks_like_object_id(raw) else {"roomName": raw}
            try:
                data = await self._client.get(endpoint, params=param)
            except NotFound:
                continue
            info = data.get(key)
            if info:
                room = Room(room_id=info["_id"], name=info.get("name", raw), room_type=room_type)
                self._cache_put(room)
                return room

        raise NotFound(
            f"channel not found: {channel}",
            hint="Pass a valid public channel or private group name/ID visible to this user.",
        )
