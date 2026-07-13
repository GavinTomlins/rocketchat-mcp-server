"""Business logic for all Rocket.Chat operations.

Framework-free: this module never imports FastMCP. Tools are thin adapters over
these methods (ADR 0001 §1, layered/thin-adapters).
"""

from __future__ import annotations

import asyncio
import base64
from typing import Any

from ..config import Settings
from ..domain import apply_compact, build_digest, format_message, group_messages
from ..errors import NotFound, RocketChatError
from ..rocketchat import RocketChatClient, RoomResolver

Json = dict[str, Any]

_UNREAD_EPOCH = "2000-01-01T00:00:00.000Z"


class RocketChatService:
    def __init__(
        self, settings: Settings, client: RocketChatClient, resolver: RoomResolver
    ) -> None:
        self._s = settings
        self._c = client
        self._rooms = resolver
        self._base = settings.base_url

    # ----- helpers -----
    def _paging(self, count: int, offset: int) -> dict[str, Any]:
        capped = min(count, self._s.max_result_items)
        return {"count": capped, "offset": offset}

    def _fmt(self, msg: Json) -> Json:
        return format_message(msg, self._base)

    def _identity(self) -> dict[str, Any]:
        """Optional display-identity fields (alias/emoji/avatar) for outgoing
        messages. Empty when no bot identity is configured."""
        fields: dict[str, Any] = {}
        if self._s.bot_alias:
            fields["alias"] = self._s.bot_alias
        if self._s.bot_emoji:
            fields["emoji"] = self._s.bot_emoji
        if self._s.bot_avatar_url:
            fields["avatar"] = self._s.bot_avatar_url
        return fields

    def _shape_messages(self, raw: list[Json], *, group: bool, compact: bool) -> list[Json]:
        items = [self._fmt(m) for m in raw or []]
        if group:
            items = group_messages(items, window_s=self._s.group_window_s)
        if compact:
            items = [apply_compact(i, self._s.compact_truncate) for i in items]
        return items

    def _channel_obj(self, info: Json) -> Json:
        last = info.get("lastMessage") or {}
        return {
            "id": info.get("_id"),
            "name": info.get("name") or info.get("fname"),
            "type": info.get("t"),
            "members": info.get("usersCount"),
            "msgs": info.get("msgs"),
            "topic": info.get("topic"),
            "last_message": last.get("msg"),
        }

    def _user_obj(self, u: Json) -> Json:
        return {
            "id": u.get("_id"),
            "username": u.get("username"),
            "name": u.get("name"),
            "status": u.get("status"),
            "roles": u.get("roles"),
        }

    # ===== Channels =====
    async def list_channels(self, count: int, offset: int, query: str | None) -> Json:
        params = self._paging(count, offset)
        if query:
            params["query"] = f'{{"name":{{"$regex":"{query}"}}}}'
        data = await self._c.get("/channels.list", params=params)
        return {
            "total": data.get("total", 0),
            "channels": [self._channel_obj(c) for c in data.get("channels") or []],
        }

    async def list_joined_channels(self, count: int, offset: int) -> Json:
        data = await self._c.get("/channels.list.joined", params=self._paging(count, offset))
        return {
            "total": data.get("total", 0),
            "channels": [self._channel_obj(c) for c in data.get("channels") or []],
        }

    async def get_channel_info(self, channel: str) -> Json:
        room = await self._rooms.resolve(channel)
        endpoint = "/groups.info" if room.room_type == "p" else "/channels.info"
        key = "group" if room.room_type == "p" else "channel"
        # Discussions may not answer *.info by id; fall back to the resolved room.
        info: Json = {}
        try:
            data = await self._c.get(endpoint, params={"roomId": room.room_id})
            info = data.get(key) or {}
        except RocketChatError:
            info = {}
        merged = {"_id": room.room_id, "name": room.name, "t": room.room_type, **info}
        return self._channel_obj(merged)

    async def list_groups(self, count: int, offset: int) -> Json:
        data = await self._c.get("/groups.listAll", params=self._paging(count, offset))
        return {
            "total": data.get("total", 0),
            "groups": [self._channel_obj(g) for g in data.get("groups") or []],
        }

    async def get_channel_members(self, channel: str, count: int, offset: int) -> Json:
        room = await self._rooms.resolve(channel)
        endpoint = "/groups.members" if room.room_type == "p" else "/channels.members"
        data = await self._c.get(
            endpoint, params={"roomId": room.room_id, **self._paging(count, offset)}
        )
        return {
            "channel": room.name,
            "room_id": room.room_id,
            "total": data.get("total", 0),
            "members": [self._user_obj(m) for m in data.get("members") or []],
        }

    # ===== Messages =====
    async def get_channel_messages(
        self,
        channel: str,
        count: int,
        offset: int,
        group: bool,
        expand_threads: bool,
        compact: bool,
    ) -> Json:
        room = await self._rooms.resolve(channel)
        data = await self._c.get(
            room.history_endpoint,
            params={"roomId": room.room_id, **self._paging(count, offset)},
        )
        raw = data.get("messages") or []
        messages = self._shape_messages(raw, group=group, compact=compact)
        result: Json = {
            "channel": room.name,
            "room_id": room.room_id,
            "count": len(messages),
            "messages": messages,
        }
        if expand_threads:
            errors = await self._expand_threads(messages, compact=compact)
            if errors:
                result["errors"] = errors
        return result

    async def _expand_threads(self, messages: list[Json], *, compact: bool) -> list[str]:
        """Fetch replies for messages with threads, concurrently. Errors surfaced."""
        targets: list[tuple[Json, str]] = []
        for m in messages:
            if m.get("thread_replies"):
                tid = (m.get("ids") or [m.get("id")])[0]
                if tid:
                    targets.append((m, tid))
        if not targets:
            return []

        async def fetch(tid: str) -> list[Json]:
            data = await self._c.get("/chat.getThreadMessages", params={"tmid": tid, "count": 50})
            return self._shape_messages(data.get("messages") or [], group=False, compact=compact)

        results = await asyncio.gather(*(fetch(tid) for _, tid in targets), return_exceptions=True)
        errors: list[str] = []
        for (msg, tid), res in zip(targets, results, strict=True):
            if isinstance(res, BaseException):
                errors.append(f"thread {tid}: {res}")
            else:
                msg["thread"] = res
        return errors

    async def search_messages(
        self, channel: str, search_text: str, count: int, compact: bool
    ) -> Json:
        room = await self._rooms.resolve(channel)
        data = await self._c.get(
            "/chat.search",
            params={"roomId": room.room_id, "searchText": search_text, "count": count},
        )
        messages = self._shape_messages(data.get("messages") or [], group=False, compact=compact)
        return {
            "channel": room.name,
            "room_id": room.room_id,
            "search_text": search_text,
            "count": len(messages),
            "messages": messages,
        }

    async def get_message_context(
        self, channel: str, message_id: str, before: int, after: int, compact: bool
    ) -> Json:
        room = await self._rooms.resolve(channel)
        target_data = await self._c.get("/chat.getMessage", params={"msgId": message_id})
        target = target_data.get("message") or {}
        ts = target.get("ts")

        async def hist(params: dict[str, Any]) -> list[Json]:
            data = await self._c.get(
                room.history_endpoint, params={"roomId": room.room_id, **params}
            )
            return data.get("messages") or []

        before_raw, after_raw = await asyncio.gather(
            hist({"latest": ts, "count": before}),
            hist({"oldest": ts, "count": after + 1 + 20}),
        )
        after_chrono = list(reversed(after_raw))
        combined = before_raw + [m for m in after_chrono if m.get("_id") != message_id]
        seen: set[str] = set()
        ordered: list[Json] = []
        for m in [target, *combined]:
            mid = m.get("_id")
            if mid and mid not in seen:
                seen.add(mid)
                ordered.append(m)
        messages = self._shape_messages(ordered, group=False, compact=compact)
        for m in messages:
            if m.get("id") == message_id:
                m["is_target"] = True
        return {
            "channel": room.name,
            "room_id": room.room_id,
            "target_id": message_id,
            "count": len(messages),
            "messages": messages,
        }

    async def send_message(self, channel: str, text: str) -> Json:
        # Resolve first so display names and discussions post correctly
        # (postMessage's channel param only accepts the internal name).
        room = await self._rooms.resolve(channel)
        payload = {"channel": room.name, "text": text, **self._identity()}
        data = await self._c.post("/chat.postMessage", payload)
        msg = data.get("message") or {}
        return {
            "status": "sent",
            "id": msg.get("_id"),
            "channel": room.name,
            "room_id": room.room_id,
            "ts": msg.get("ts"),
        }

    async def edit_message(self, room_id: str, message_id: str, text: str) -> Json:
        data = await self._c.post(
            "/chat.update", {"roomId": room_id, "msgId": message_id, "text": text}
        )
        msg = data.get("message") or {}
        return {"status": "edited", "id": message_id, "ts": msg.get("ts")}

    async def delete_message(self, room_id: str, message_id: str) -> Json:
        await self._c.post("/chat.delete", {"roomId": room_id, "msgId": message_id})
        return {"status": "deleted", "id": message_id}

    # ===== Threads =====
    async def get_thread_messages(self, thread_id: str, count: int, compact: bool) -> Json:
        data = await self._c.get(
            "/chat.getThreadMessages", params={"tmid": thread_id, "count": count}
        )
        messages = self._shape_messages(data.get("messages") or [], group=False, compact=compact)
        return {"thread_id": thread_id, "count": len(messages), "messages": messages}

    async def reply_to_thread(self, thread_id: str, text: str, channel: str | None) -> Json:
        rid: str | None
        if channel:
            room = await self._rooms.resolve(channel)
            rid = room.room_id
        else:
            parent = await self._c.get("/chat.getMessage", params={"msgId": thread_id})
            rid = (parent.get("message") or {}).get("rid")
            if not rid:
                raise NotFound(
                    f"could not resolve room for thread {thread_id}",
                    hint="Pass the channel explicitly.",
                )
        message = {"rid": rid, "msg": text, "tmid": thread_id, **self._identity()}
        data = await self._c.post("/chat.sendMessage", {"message": message})
        msg = data.get("message") or {}
        return {
            "status": "sent",
            "id": msg.get("_id"),
            "thread_id": thread_id,
            "ts": msg.get("ts"),
        }

    # ===== Reactions / Pins =====
    async def add_reaction(self, message_id: str, emoji: str) -> Json:
        await self._c.post("/chat.react", {"messageId": message_id, "emoji": emoji})
        return {"status": "reacted", "message_id": message_id, "emoji": emoji}

    async def pin_message(self, message_id: str) -> Json:
        await self._c.post("/chat.pinMessage", {"messageId": message_id})
        return {"status": "pinned", "id": message_id}

    async def unpin_message(self, message_id: str) -> Json:
        await self._c.post("/chat.unPinMessage", {"messageId": message_id})
        return {"status": "unpinned", "id": message_id}

    async def get_pinned_messages(
        self, channel: str, count: int, offset: int, compact: bool
    ) -> Json:
        room = await self._rooms.resolve(channel)
        data = await self._c.get(
            "/chat.getPinnedMessages",
            params={"roomId": room.room_id, **self._paging(count, offset)},
        )
        messages = self._shape_messages(data.get("messages") or [], group=False, compact=compact)
        return {
            "channel": room.name,
            "room_id": room.room_id,
            "count": len(messages),
            "messages": messages,
        }

    # ===== Users =====
    async def list_users(self, count: int, offset: int, query: str | None) -> Json:
        params = self._paging(count, offset)
        if query:
            params["query"] = f'{{"name":{{"$regex":"{query}"}}}}'
        data = await self._c.get("/users.list", params=params)
        return {
            "total": data.get("total", 0),
            "users": [self._user_obj(u) for u in data.get("users") or []],
        }

    async def get_user_info(self, username: str) -> Json:
        data = await self._c.get("/users.info", params={"username": username})
        return self._user_obj(data.get("user") or {})

    # ===== DMs =====
    async def list_dms(self, count: int, offset: int) -> Json:
        data = await self._c.get("/im.list", params=self._paging(count, offset))
        return {
            "total": data.get("total", 0),
            "dms": [
                {
                    "id": d.get("_id"),
                    "usernames": d.get("usernames"),
                    "last_message": (d.get("lastMessage") or {}).get("msg"),
                    "msgs": d.get("msgs"),
                    "updated_at": d.get("_updatedAt"),
                }
                for d in data.get("ims") or []
            ],
        }

    async def send_dm(self, username: str, text: str) -> Json:
        created = await self._c.post("/im.create", {"username": username})
        rid = (created.get("room") or {}).get("_id")
        message = {"rid": rid, "msg": text, **self._identity()}
        data = await self._c.post("/chat.sendMessage", {"message": message})
        msg = data.get("message") or {}
        return {
            "status": "sent",
            "id": msg.get("_id"),
            "to": username,
            "room_id": rid,
            "ts": msg.get("ts"),
        }

    # ===== Files =====
    async def list_room_files(self, channel: str, count: int, offset: int) -> Json:
        room = await self._rooms.resolve(channel)
        endpoint = "/groups.files" if room.room_type == "p" else "/channels.files"
        data = await self._c.get(
            endpoint, params={"roomId": room.room_id, **self._paging(count, offset)}
        )
        return {
            "channel": room.name,
            "room_id": room.room_id,
            "total": data.get("total", 0),
            "files": [
                {
                    "id": f.get("_id"),
                    "name": f.get("name"),
                    "type": f.get("type"),
                    "size": f.get("size"),
                    "user": (f.get("user") or {}).get("username"),
                    "url": f"{self._base}/file-upload/{f.get('_id')}/{f.get('name')}",
                }
                for f in data.get("files") or []
            ],
        }

    async def download_file(self, url: str) -> tuple[bytes, str]:
        """Return ``(data, content_type)``; guards enforced in the client."""
        return await self._c.download(url)

    async def send_file(
        self,
        channel: str,
        content_b64: str,
        filename: str,
        mime_type: str,
        message: str,
    ) -> Json:
        room = await self._rooms.resolve(channel)
        try:
            content = base64.b64decode(content_b64, validate=True)
        except (ValueError, base64.binascii.Error) as e:  # type: ignore[attr-defined]
            raise RocketChatError(
                "content is not valid base64", hint="Provide base64-encoded file bytes."
            ) from e
        # Escape header-injection characters in the filename (S: upload guard).
        safe_name = filename.replace('"', "").replace("\\", "")
        await self._c.upload(room.room_id, content, safe_name, mime_type, message)
        return {
            "status": "uploaded",
            "channel": room.name,
            "room_id": room.room_id,
            "message": message,
        }

    # ===== Analytics =====
    async def get_channel_digest(self, channel: str, hours: int) -> Json:
        room = await self._rooms.resolve(channel)
        data = await self._c.get(
            room.history_endpoint, params={"roomId": room.room_id, "count": 500}
        )
        digest = build_digest(data.get("messages") or [], hours)
        return {"channel": room.name, "room_id": room.room_id, **digest}

    async def get_mentions(self, channel: str, count: int, offset: int, compact: bool) -> Json:
        room = await self._rooms.resolve(channel)
        data = await self._c.get(
            "/chat.getMentionedMessages",
            params={"roomId": room.room_id, **self._paging(count, offset)},
        )
        messages = self._shape_messages(data.get("messages") or [], group=False, compact=compact)
        return {
            "channel": room.name,
            "room_id": room.room_id,
            "count": len(messages),
            "messages": messages,
        }

    async def get_unread_channels(self) -> Json:
        data = await self._c.get("/subscriptions.get", params={"updatedSince": _UNREAD_EPOCH})
        rows = []
        for s in data.get("update") or []:
            unread = s.get("unread", 0) or 0
            if unread <= 0:
                continue
            rows.append(
                {
                    "room_id": s.get("rid"),
                    "name": s.get("name"),
                    "type": s.get("t"),
                    "unread": unread,
                    "user_mentions": s.get("userMentions", 0),
                    "group_mentions": s.get("groupMentions", 0),
                }
            )
        rows.sort(key=lambda r: r["unread"], reverse=True)
        return {"total": len(rows), "channels": rows}

    async def mark_as_read(self, channel: str) -> Json:
        room = await self._rooms.resolve(channel)
        await self._c.post("/subscriptions.read", {"rid": room.room_id})
        return {"status": "marked_read", "channel": room.name, "room_id": room.room_id}
