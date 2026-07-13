"""Channel digest aggregation — moves summarisation off the LLM."""

from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime, timedelta
from typing import Any

Json = dict[str, Any]


def build_digest(messages: list[Json], hours: int) -> Json:
    """Summarise raw RC messages from the last ``hours`` into activity counts."""
    cutoff = datetime.now(UTC) - timedelta(hours=hours)
    users: Counter[str] = Counter()
    threads = 0
    files = 0
    total = 0

    for msg in messages:
        ts = msg.get("ts")
        parsed = _parse(ts)
        if parsed is not None and parsed < cutoff:
            continue
        total += 1
        u = (msg.get("u") or {}).get("username")
        if u:
            users[u] += 1
        if msg.get("tcount"):
            threads += 1
        if msg.get("files"):
            files += len(msg["files"])

    return {
        "period_hours": hours,
        "total_messages": total,
        "active_users": [{"user": u, "count": c} for u, c in users.most_common()],
        "threads": threads,
        "files_shared": files,
    }


def _parse(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None
