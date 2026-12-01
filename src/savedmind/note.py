"""The saved-item/v1 note: one JSON object per saved post, also written as a Markdown file.

The Markdown file is for people (open it in any editor or Obsidian); the JSON in the
database is what tools read. Both carry the same fields. See SPEC.md.
"""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path

SCHEMA_ID = "saved-item/v1"


def iso(ts: int | float | None) -> str:
    if not ts:
        return ""
    return datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def build(item: dict, media: dict, claude_note: dict, transcript: dict | None, frames: list[dict],
          usage: dict) -> dict:
    note = {
        "schema": SCHEMA_ID,
        "id": item["id"],
        "source": item.get("source", "instagram"),
        "url": item["url"],
        "creator": media.get("creator") or item.get("owner", ""),
        "creator_name": media.get("creator_name", ""),
        "caption": media.get("caption") or item.get("caption", ""),
        "collection": item.get("collection", ""),
        "saved_at": iso(item.get("saved_at")),
        "posted_at": iso(media.get("posted_at")),
        "media_kind": media.get("media_kind", "video"),
        "duration": media.get("duration", 0),
    }
    note.update(claude_note)
    note["transcript"] = (transcript or {}).get("text", "")
    note["transcript_language"] = (transcript or {}).get("language", "")
    note["frames"] = frames
    note["processed"] = {"model": usage.get("model", ""), "tokens_in": usage.get("tokens_in", 0),
                         "tokens_out": usage.get("tokens_out", 0), "at": iso(time.time())}
    return note


def stub(item: dict, reason: str) -> dict:
    """What we keep when a post cannot be downloaded (deleted, private, region-locked)."""
    return {
        "schema": SCHEMA_ID, "id": item["id"], "source": item.get("source", "instagram"),
        "url": item["url"], "creator": item.get("owner", ""), "caption": item.get("caption", ""),
        "collection": item.get("collection", ""), "saved_at": iso(item.get("saved_at")),
        "unavailable": reason,
    }


def _y(v) -> str:
    return json.dumps(v, ensure_ascii=False)


def to_markdown(note: dict) -> str:
    fm_keys = ["schema", "id", "source", "url", "creator", "collection", "saved_at", "posted_at",
               "media_kind", "duration", "kind", "spoken_language", "topics"]
    lines = ["---"]
    for k in fm_keys:
        if k in note and note[k] not in ("", None, []):
            lines.append(f"{k}: {_y(note[k])}")
    lines.append("---")
    lines.append(f"# {note.get('title') or note.get('url')}")
    if note.get("unavailable"):
        lines += ["", f"_Could not be opened: {note['unavailable']}_"]
    if note.get("summary"):
        lines += ["", note["summary"]]
    if note.get("why_saved"):
        lines += ["", f"**Why saved:** {note['why_saved']}"]

    def section(title: str, items: list) -> None:
        if items:
            lines.extend(["", f"## {title}", *[f"- {x}" for x in items]])

    section("Key points", note.get("key_points", []))
    section("On-screen text", note.get("on_screen_text", []))
    section("Tools and products", note.get("tools_and_products", []))
    section("People and brands", note.get("people_and_brands", []))
    section("Places", note.get("places", []))
    section("Scenes", [f"{int(s['t']) // 60}:{int(s['t']) % 60:02d} {s['what']}"
                       for s in note.get("scenes", [])])
    section("Search terms", [", ".join(note.get("search_terms", []))] if note.get("search_terms") else [])
    if note.get("caption"):
        lines += ["", "## Caption", note["caption"]]
    if note.get("transcript"):
        lines += ["", "## Transcript", note["transcript"]]
    if note.get("frames"):
        lines += ["", "## Frames", *[f"![{f['t']}s](../{f['file']})" for f in note["frames"]]]
    return "\n".join(lines) + "\n"


def write_markdown(note: dict, notes_dir: Path) -> Path:
    notes_dir.mkdir(parents=True, exist_ok=True)
    p = notes_dir / f"{note['id']}.md"
    p.write_text(to_markdown(note), encoding="utf-8")
    return p
