"""Room name→ID resolution with a TTL cache.

Fixes two Go-server defects: the cache never invalidated on rename (S: stale
cache) and history calls assumed public channels only (D6). Resolution records
the room *type* so callers pick the right history endpoint.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

from ..errors import NotFound, RocketChatError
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

    def _cache_put(self, room: Room, *aliases: str) -> None:
        now = time.monotonic()
        for key in (room.name, room.room_id, *aliases):
            if key:
                self._cache[key] = (now, room)

    async def resolve(self, channel: str) -> Room:
        """Resolve a channel name, display name, ID, or discussion into a Room.

        Resolution order:
        1. TTL cache.
        2. ``channels.info`` then ``groups.info`` by roomName/roomId.
        3. Subscriptions scan — matches by display name (``fname``) across all
           rooms the account can access, including Discussions (whose internal
           ``name`` is an opaque slug).
        4. Spotlight search — a last resort for public rooms not subscribed to.
        """
        raw = channel.lstrip("#")
        cached = self._cache_get(raw)
        if cached is not None:
            return cached

        room = await self._resolve_by_info(raw)
        if room is None:
            room = await self._resolve_by_subscription(raw)
        if room is None:
            room = await self._resolve_by_spotlight(raw)
        if room is not None:
            self._cache_put(room, raw)
            return room

        raise NotFound(
            f"channel not found: {channel}",
            hint=(
                "No channel, group, or discussion matched that name or display name. "
                "Rocket.Chat resolves by internal name (not the display name shown in "
                "the UI); use get_channel_info or list_channels to find the exact name."
            ),
        )

    async def _resolve_by_info(self, raw: str) -> Room | None:
        """Direct lookup via channels.info then groups.info."""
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
                return Room(room_id=info["_id"], name=info.get("name", raw), room_type=room_type)
        return None

    async def _resolve_by_subscription(self, raw: str) -> Room | None:
        """Match a display name (fname) or name against the account's rooms.

        Reliable for anything the account can access — channels, groups, DMs and
        Discussions — which is exactly the set it can read or post to.
        """
        try:
            data = await self._client.get("/subscriptions.get")
        except RocketChatError:
            return None
        lowered = raw.lower()
        fallback: dict[str, object] | None = None
        for sub in data.get("update") or []:
            if not sub.get("rid"):
                continue
            fname = str(sub.get("fname") or "").lower()
            name = str(sub.get("name") or "").lower()
            if fname == lowered or name == lowered:
                return self._room_from_sub(sub, raw)
            if fallback is None and (lowered in fname or lowered in name):
                fallback = sub
        return self._room_from_sub(fallback, raw) if fallback else None

    @staticmethod
    def _room_from_sub(sub: dict[str, object], raw: str) -> Room:
        room_type = sub.get("t") if sub.get("t") in ("c", "p", "d") else "c"
        return Room(
            room_id=str(sub["rid"]),
            name=str(sub.get("name") or sub.get("fname") or raw),
            room_type=str(room_type),
        )

    async def _resolve_by_spotlight(self, raw: str) -> Room | None:
        """Fallback that matches by display name and finds Discussions."""
        try:
            data = await self._client.get("/spotlight", params={"query": raw})
        except RocketChatError:
            return None
        rooms = data.get("rooms") or []
        lowered = raw.lower()

        def rank(r: dict[str, object]) -> int:
            fname = str(r.get("fname") or "").lower()
            name = str(r.get("name") or "").lower()
            if fname == lowered or name == lowered:
                return 0
            if lowered in fname or lowered in name:
                return 1
            return 2

        best = min(rooms, key=rank, default=None)
        if best is None or rank(best) == 2:
            return None
        room_type = best.get("t") if best.get("t") in ("c", "p", "d") else "c"
        return Room(
            room_id=str(best["_id"]),
            name=str(best.get("name") or best.get("fname") or raw),
            room_type=str(room_type),
        )
