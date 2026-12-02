"""Read Instagram's "Download your information" export (JSON or HTML) and pull out saved posts.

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
from datetime import datetime, timezone
from html.parser import HTMLParser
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


# ---- HTML exports -------------------------------------------------------------------------
# The HTML export is built from table rows. Each save is:
#   <tr><td>URL <a href="post link">post link</a></td></tr>        <- the saved post (a real link)
#   <tr><td>Caption</td><td>text</td></tr>                          <- label cell, value cell
#   ... Owner: <tr><td>URL</td><td>their website</td></tr>, Name, Username rows ...
#   <div>Nov 30, 2026 7:37 pm</div>                                 <- save time, outside any table
# We read rows and cells by structure. Text a creator controls (caption, name, website) only
# ever lands in a value cell, and value cells are never read as labels or as saved posts.

DATE_RE = re.compile(r"^[A-Z][a-z]{2} \d{1,2}, \d{4} \d{1,2}:\d{2}\s?[ap]m$")


class _Rows(HTMLParser):
    """Turns the page into a list of rows (list of cells) and loose text outside tables."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.items: list = []  # ("row", [cell, ...]) or ("text", str)
        self._rows: list[list[dict]] = []
        self._cells: list[dict] = []
        self._href: str | None = None
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("style", "script", "head"):
            self._skip += 1
        elif tag == "tr":
            self._rows.append([])
        elif tag in ("td", "th") and self._rows:
            cell = {"text": [], "links": []}
            self._rows[-1].append(cell)
            self._cells.append(cell)
        elif tag == "a":
            self._href = dict(attrs).get("href") or ""

    def handle_endtag(self, tag):
        if tag in ("style", "script", "head") and self._skip:
            self._skip -= 1
        elif tag in ("td", "th") and self._cells:
            self._cells.pop()
        elif tag == "tr" and self._rows:
            self.items.append(("row", self._rows.pop()))
        elif tag == "a":
            self._href = None

    def handle_data(self, data):
        t = data.strip()
        if not t or self._skip:
            return
        if not self._cells:
            self.items.append(("text", t))
        elif self._href is not None:
            self._cells[-1]["links"].append((self._href, t))
        else:
            self._cells[-1]["text"].append(t)


def _html_time(text: str) -> int:
    text = re.sub(r"\s+", " ", text)
    try:
        return int(datetime.strptime(text, "%b %d, %Y %I:%M %p").replace(tzinfo=timezone.utc).timestamp())
    except ValueError:
        return 0


def parse_html(page: str) -> list[SavedEntry]:
    p = _Rows()
    p.feed(page)
    out: list[SavedEntry] = []
    cur: SavedEntry | None = None
    collection, pending_name = "", ""
    for kind, val in p.items:
        if kind == "text":
            if cur is not None and DATE_RE.match(val):
                cur.saved_at = _html_time(val) or cur.saved_at
            continue
        cells = val
        if len(cells) == 1:
            c = cells[0]
            # The saved post: a cell whose own label is "URL" and that holds a real link.
            if c["text"][:1] == ["URL"] and len(c["links"]) == 1:
                href, shown = c["links"][0]
                n = normalize_url(href)
                if n and normalize_url(shown) and normalize_url(shown)[0] == n[0]:
                    cur = SavedEntry(n[0], n[1], n[2], collection=collection)
                    out.append(cur)
            continue
        if len(cells) != 2 or len(cells[0]["text"]) != 1 or cells[0]["links"]:
            continue
        label, value = cells[0]["text"][0], "\n".join(cells[1]["text"])
        if label == "Type":  # "Name / Type / Privacy / Update time" rows head a collection
            collection, cur = pending_name, None
        pending_name = value if label == "Name" else ""
        if cur is None:
            continue
        if label == "Caption" and not cur.caption:
            cur.caption = value
        elif label == "Username" and not cur.owner:
            cur.owner = value.lstrip("@")
    return out


def _json_sources(path: Path) -> Iterable[tuple[str, Any]]:
    def wanted(name: str) -> bool:
        n = Path(name).name.lower()
        return n.endswith((".json", ".html")) and "saved" in n

    def load(name: str, raw: str) -> Any:
        return ("html", raw) if name.lower().endswith(".html") else json.loads(raw)

    if path.is_file() and path.suffix.lower() == ".zip":
        with zipfile.ZipFile(path) as z:
            for name in z.namelist():
                if wanted(name):
                    yield name, load(name, z.read(name).decode("utf-8"))
    elif path.is_file():
        yield path.name, load(path.name, path.read_text(encoding="utf-8"))
    elif path.is_dir():
        for p in sorted(path.rglob("*")):
            if p.is_file() and p.suffix.lower() == ".zip":
                yield from _json_sources(p)
            elif p.is_file() and wanted(p.name):
                yield str(p), load(p.name, p.read_text(encoding="utf-8"))


def read_export(path: str | Path) -> list[SavedEntry]:
    """All saved posts in an export, merged by shortcode (collections fill in the group name)."""
    merged: dict[str, SavedEntry] = {}
    for name, data in _json_sources(Path(path).expanduser()):
        found = parse_html(data[1]) if isinstance(data, tuple) else parse_json(data)
        for e in found:
            cur = merged.get(e.shortcode)
            if cur is None:
                merged[e.shortcode] = e
                continue
            cur.owner = cur.owner or e.owner
            cur.caption = cur.caption or e.caption
            cur.collection = cur.collection or e.collection
            cur.saved_at = max(cur.saved_at, e.saved_at)
    return sorted(merged.values(), key=lambda e: e.saved_at, reverse=True)
