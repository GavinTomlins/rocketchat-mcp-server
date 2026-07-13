"""Pure-function tests for the token-economy domain logic."""

from __future__ import annotations

from datetime import UTC

from rocketchat_mcp.domain import apply_compact, build_digest, format_message, group_messages

BASE = "https://chat.example.com"


def _msg(_id, user, text, ts, **extra):
    return {"_id": _id, "u": {"username": user}, "msg": text, "ts": ts, **extra}


def test_format_message_absolutizes_file_url():
    files = [{"_id": "f1", "name": "a.png", "type": "image/png", "size": 10}]
    raw = _msg("m1", "alice", "hi", "2026-07-13T10:00:00.000Z", files=files)
    out = format_message(raw, BASE)
    assert out["file"]["url"] == f"{BASE}/file-upload/f1/a.png"
    assert out["user"] == "alice"


def test_group_messages_merges_same_user_within_window():
    msgs = [
        format_message(_msg("m2", "alice", "second", "2026-07-13T10:00:30.000Z"), BASE),
        format_message(_msg("m1", "alice", "first", "2026-07-13T10:00:00.000Z"), BASE),
    ]
    grouped = group_messages(msgs, window_s=60)
    assert len(grouped) == 1
    assert grouped[0]["grouped"] is True
    assert grouped[0]["ids"] == ["m2", "m1"]
    assert grouped[0]["texts"] == ["second", "first"]


def test_group_messages_splits_when_window_exceeded():
    msgs = [
        format_message(_msg("m2", "alice", "later", "2026-07-13T10:05:00.000Z"), BASE),
        format_message(_msg("m1", "alice", "early", "2026-07-13T10:00:00.000Z"), BASE),
    ]
    grouped = group_messages(msgs, window_s=60)
    assert len(grouped) == 2


def test_group_messages_splits_different_users():
    msgs = [
        format_message(_msg("m2", "bob", "hi", "2026-07-13T10:00:10.000Z"), BASE),
        format_message(_msg("m1", "alice", "yo", "2026-07-13T10:00:00.000Z"), BASE),
    ]
    assert len(group_messages(msgs, window_s=60)) == 2


def test_apply_compact_truncates_and_strips():
    item = format_message(_msg("m1", "alice", "x" * 300, "2026-07-13T10:00:00.000Z"), BASE)
    compact = apply_compact(item, limit=200)
    assert set(compact.keys()) == {"id", "user", "text", "ts"}
    assert compact["text"].endswith("…")
    assert len(compact["text"]) == 201


def test_apply_compact_grouped_shape():
    item = {"grouped": True, "ids": ["a", "b"], "user": "alice", "texts": ["one", "two"], "ts": "t"}
    compact = apply_compact(item, limit=200)
    assert set(compact.keys()) == {"ids", "user", "texts", "ts"}


def test_build_digest_counts_active_users():
    from datetime import datetime

    now = datetime.now(UTC).isoformat().replace("+00:00", "Z")
    msgs = [
        {"_id": "1", "u": {"username": "alice"}, "msg": "a", "ts": now, "tcount": 2},
        {"_id": "2", "u": {"username": "alice"}, "msg": "b", "ts": now},
        {"_id": "3", "u": {"username": "bob"}, "msg": "c", "ts": now, "files": [{"_id": "f"}]},
    ]
    digest = build_digest(msgs, hours=24)
    assert digest["total_messages"] == 3
    assert digest["threads"] == 1
    assert digest["files_shared"] == 1
    assert digest["active_users"][0] == {"user": "alice", "count": 2}
