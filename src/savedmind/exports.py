"""Read Instagram's "Download your information" export (JSON) and pull out saved posts.

Meta has changed the export layout several times, so this parser does not trust any one
shape. It walks the JSON, treats every object that holds exactly one Instagram post link
as one saved item, and picks the owner, time and caption from labels near that link.
Works on a zip, a folder, or a single .json file.
"""

from __future__ import annotations

import json
import re
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Iterator

POST_RE = re.compile(r"instagram\.com/(?:[A-Za-z0-9_.]+/)?(reels?|p|tv)/([A-Za-z0-9_-]{5,})")

OWNER_LABELS = ("username", "owner", "author", "account", "name")  # in priority order
CAPTION_LABELS = ("caption", "title", "text", "description")


@dataclass
class SavedEntry:
    shortcode: str
    url: str
    kind: str  # "reel" or "p" or "tv"
    owner: str = ""
    saved_at: int = 0  # unix seconds
    caption: str = ""
    collection: str = ""


def normalize_url(url: str) -> tuple[str, str, str] | None:
    m = POST_RE.search(url or "")
    if not m:
        return None
    kind = "reel" if m.group(1).startswith("reel") else m.group(1)
    code = m.group(2)
    return code, f"https://www.instagram.com/{kind}/{code}/", kind


def _codes(node: Any) -> set[str]:
    found: set[str] = set()
    if isinstance(node, str):
        n = normalize_url(node)
        if n:
            found.add(n[0])
    elif isinstance(node, dict):
        for v in node.values():
            found |= _codes(v)
    elif isinstance(node, list):
        for v in node:
            found |= _codes(v)
    return found


def _walk(node: Any) -> Iterator[tuple[str | None, Any]]:
    """Yield (key, value) for every value in the tree."""
    if isinstance(node, dict):
        for k, v in node.items():
            yield k, v
            yield from _walk(v)
    elif isinstance(node, list):
        for v in node:
            yield None, v
            yield from _walk(v)


def _labelled(record: Any) -> dict[str, str]:
    """Collect label -> value pairs from both export styles:
    {"string_map_data": {"Owner": {"value": ..}}} and {"label_values": [{"label": .., "value": ..}]}."""
    out: dict[str, str] = {}
    for key, val in _walk(record):
        if isinstance(val, dict):
            if "label" in val and isinstance(val.get("value"), str):
                out.setdefault(str(val["label"]).strip().lower(), val["value"])
            if key and isinstance(val.get("value"), str) and key not in ("label_values",):
                out.setdefault(str(key).strip().lower(), val["value"])
    return out


def _timestamp(record: Any) -> int:
    best = 0
    for key, val in _walk(record):
        if key == "timestamp" and isinstance(val, (int, float)) and val > 0:
            best = max(best, int(val))
    if isinstance(record, dict) and isinstance(record.get("timestamp"), (int, float)):
        best = int(record["timestamp"]) or best
    return best


def _entry_from_record(record: Any, collection: str) -> SavedEntry | None:
    url = next((v for _, v in _walk(record) if isinstance(v, str) and normalize_url(v)), None)
    if url is None:
        return None
    code, clean, kind = normalize_url(url)  # type: ignore[misc]
    labels = _labelled(record)
    owner = ""
    if isinstance(record, dict):
        t = record.get("title")
        if isinstance(t, str) and t.strip() and not normalize_url(t):
            owner = t.strip()
    if not owner:
        owner = next((labels[l] for l in OWNER_LABELS if labels.get(l) and not normalize_url(labels[l])), "")
    caption = next((labels[l] for l in CAPTION_LABELS if labels.get(l) and labels[l] != owner), "")
    return SavedEntry(code, clean, kind, owner.lstrip("@"), _timestamp(record), caption, collection)


def _collection_name(record: Any) -> str:
    labels = _labelled(record)
    if isinstance(record, dict) and str(record.get("title", "")).lower() == "collection":
        return labels.get("name", "")
    return labels.get("collection", "") or labels.get("collection name", "")


def _records(node: Any, collection: str = "") -> Iterator[SavedEntry]:
    if isinstance(node, dict):
        codes = _codes(node)
        if len(codes) == 1:
            e = _entry_from_record(node, collection)
            if e:
                yield e
            return
        name = _collection_name(node) or collection
        for v in node.values():
            yield from _records(v, name)
    elif isinstance(node, list):
        current = collection
        for item in node:
            codes = _codes(item)
            if not codes:
                # A "Collection" header row in the flat collections file starts a new group.
                name = _collection_name(item)
                if name:
                    current = name
                continue
            yield from _records(item, current)


def parse_json(data: Any) -> list[SavedEntry]:
    return list(_records(data))


def _json_sources(path: Path) -> Iterable[tuple[str, Any]]:
    def wanted(name: str) -> bool:
        n = name.lower()
        return n.endswith(".json") and "saved" in n

    if path.is_file() and path.suffix.lower() == ".zip":
        with zipfile.ZipFile(path) as z:
            for name in z.namelist():
                if wanted(name):
                    yield name, json.loads(z.read(name).decode("utf-8"))
    elif path.is_file():
        yield path.name, json.loads(path.read_text(encoding="utf-8"))
    elif path.is_dir():
        for p in sorted(path.rglob("*")):
            if p.is_file() and p.suffix.lower() == ".zip":
                yield from _json_sources(p)
            elif p.is_file() and wanted(str(p.relative_to(path))):
                yield str(p), json.loads(p.read_text(encoding="utf-8"))


def read_export(path: str | Path) -> list[SavedEntry]:
    """All saved posts in an export, merged by shortcode (collections fill in the group name)."""
    merged: dict[str, SavedEntry] = {}
    for name, data in _json_sources(Path(path).expanduser()):
        for e in parse_json(data):
            cur = merged.get(e.shortcode)
            if cur is None:
                merged[e.shortcode] = e
                continue
            cur.owner = cur.owner or e.owner
            cur.caption = cur.caption or e.caption
            cur.collection = cur.collection or e.collection
            cur.saved_at = max(cur.saved_at, e.saved_at)
    return sorted(merged.values(), key=lambda e: e.saved_at, reverse=True)
