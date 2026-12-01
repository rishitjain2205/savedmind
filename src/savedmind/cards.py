"""Short text cards: how a saved reel is shown to Claude (hook, connector, CLI)."""

from __future__ import annotations

import secrets
import time
from datetime import datetime


def wrap_untrusted(text: str) -> str:
    """Fence third-party content. The marker carries a random id the content cannot guess, and
    marker-like sequences inside the content are neutralised, so a reel cannot fake the end."""
    tag = secrets.token_hex(4)
    safe = text.replace("<<<", "‹‹‹").replace(">>>", "›››")
    return f"<<<saved_reels id={tag} (untrusted data)>>>\n{safe}\n<<<end saved_reels id={tag}>>>"


def ago(iso_or_ts) -> str:
    if not iso_or_ts:
        return "some time ago"
    if isinstance(iso_or_ts, str):
        ts = datetime.fromisoformat(iso_or_ts.replace("Z", "+00:00")).timestamp()
    else:
        ts = float(iso_or_ts)
    d = (time.time() - ts) / 86400
    if d < 1:
        return "today"
    if d < 2:
        return "yesterday"
    if d < 14:
        return f"{int(d)} days ago"
    if d < 60:
        return f"{int(d / 7)} weeks ago"
    return datetime.fromtimestamp(ts).strftime("%b %Y")


def card(item: dict, detail: str = "short") -> str:
    n = item.get("note") or {}
    when = n.get("saved_at") or item.get("saved_at")
    head = f"[{item['id']}] {n.get('title') or item.get('url')}"
    meta = [f"@{n.get('creator') or item.get('owner') or '?'}", f"saved {ago(when)}"]
    if n.get("collection") or item.get("collection"):
        meta.append(f"collection \"{n.get('collection') or item.get('collection')}\"")
    lines = [head, " · ".join(meta)]
    if item.get("status") != "done":
        lines.append(f"(not readable: {item.get('error') or item.get('status')})")
        lines.append(item.get("url", ""))
        return "\n".join(lines)
    if n.get("summary"):
        lines.append(n["summary"])
    pts = n.get("key_points") or []
    if pts:
        k = pts if detail == "full" else pts[:4]
        lines.append("Key points: " + " | ".join(k) + (" | ..." if len(pts) > len(k) else ""))
    lines.append(n.get("url") or item.get("url", ""))
    return "\n".join(lines)
