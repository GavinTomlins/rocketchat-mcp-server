"""Message normalisation, grouping, and compact mode — pure functions.

These are the Go server's standout token-economy features, ported faithfully:
* :func:`format_message` normalises a raw RC message.
* :func:`group_messages` merges consecutive same-user messages within a window.
* :func:`apply_compact` strips to a minimal shape with truncated text.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

Json = dict[str, Any]


def absolutize(url: str | None, base_url: str) -> str | None:
    if not url:
        return url
    if url.startswith("http://") or url.startswith("https://"):
        return url
    return f"{base_url}{url}"


def _parse_ts(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None


def format_message(msg: Json, base_url: str) -> Json:
    """Normalise a raw Rocket.Chat message into the stable envelope."""
    user = msg.get("u", {}) or {}
    out: Json = {
        "id": msg.get("_id"),
        "text": msg.get("msg", ""),
        "user": user.get("username"),
        "ts": msg.get("ts"),
    }
    if msg.get("tmid"):
        out["thread_id"] = msg["tmid"]
    if msg.get("tcount"):
        out["thread_replies"] = msg["tcount"]

    reactions = msg.get("reactions") or {}
    if reactions:
        out["reactions"] = {
            emoji: (data.get("usernames") or []) for emoji, data in reactions.items()
        }

    attachments = msg.get("attachments") or []
    if attachments:
        out["attachments"] = [
            {
                "title": a.get("title"),
                "type": a.get("type"),
                "url": absolutize(a.get("title_link"), base_url),
                "image_url": absolutize(a.get("image_url"), base_url),
                "description": a.get("description"),
            }
            for a in attachments
        ]

    files = msg.get("files") or []
    if files:
        f = files[0]
        name = f.get("name", "")
        out["file"] = {
            "name": name,
            "type": f.get("type"),
            "size": f.get("size"),
            "url": f"{base_url}/file-upload/{f.get('_id')}/{name}",
        }
    return out


def _merge_reactions(a: Json, b: Json) -> Json:
    merged = {k: list(v) for k, v in (a or {}).items()}
    for emoji, users in (b or {}).items():
        merged.setdefault(emoji, [])
        for u in users:
            if u not in merged[emoji]:
                merged[emoji].append(u)
    return merged


def group_messages(messages: list[Json], window_s: int = 60) -> list[Json]:
    """Merge consecutive messages from the same user within ``window_s``.

    Grouped items carry ``grouped: true`` with ``ids``/``texts`` lists. Messages
    are expected newest-first (as RC returns them); grouping is order-preserving.
    """
    grouped: list[Json] = []
    for msg in messages:
        if grouped:
            prev = grouped[-1]
            same_user = prev.get("user") == msg.get("user") and msg.get("user") is not None
            no_thread = not msg.get("thread_id") and not prev.get("thread_id")
            within = _within_window(prev.get("ts"), msg.get("ts"), window_s)
            if same_user and no_thread and within:
                _merge_into(prev, msg)
                continue
        grouped.append(_to_grouped(msg))
    return grouped


def _within_window(ts_a: str | None, ts_b: str | None, window_s: int) -> bool:
    da, db = _parse_ts(ts_a), _parse_ts(ts_b)
    if da is None or db is None:
        return False
    return abs((da - db).total_seconds()) <= window_s


def _to_grouped(msg: Json) -> Json:
    out: Json = {
        "grouped": True,
        "ids": [msg.get("id")],
        "texts": [msg.get("text", "")],
        "user": msg.get("user"),
        "ts": msg.get("ts"),
    }
    for key in ("thread_id", "thread_replies", "reactions", "attachments", "file"):
        if key in msg:
            out[key] = [msg[key]] if key in ("attachments",) else msg[key]
    if "file" in msg:
        out["files"] = [msg["file"]]
        out.pop("file", None)
    return out


def _merge_into(group: Json, msg: Json) -> None:
    group["ids"].append(msg.get("id"))
    group["texts"].append(msg.get("text", ""))
    group["ts"] = msg.get("ts")  # oldest ts of the run (newest-first input)
    if "file" in msg:
        group.setdefault("files", []).append(msg["file"])
    if "attachments" in msg:
        group.setdefault("attachments", []).extend(msg["attachments"])
    if "reactions" in msg:
        group["reactions"] = _merge_reactions(group.get("reactions", {}), msg["reactions"])


def _truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + "…"


def apply_compact(item: Json, limit: int = 200) -> Json:
    """Strip a (possibly grouped) message to a minimal, truncated shape."""
    if item.get("grouped"):
        return {
            "ids": item.get("ids"),
            "user": item.get("user"),
            "texts": [_truncate(t, limit) for t in item.get("texts", [])],
            "ts": item.get("ts"),
        }
    return {
        "id": item.get("id"),
        "user": item.get("user"),
        "text": _truncate(item.get("text", ""), limit),
        "ts": item.get("ts"),
    }
