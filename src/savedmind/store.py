"""SQLite store: one row per saved post plus a full-text index over the notes.

No embeddings on purpose: Claude writes topics and search terms (synonyms, broader
categories, other languages) into every note, so plain keyword search finds the reel
whichever words you use later. Nothing but Claude touches your data.
"""

from __future__ import annotations

import json
import re
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from .exports import SavedEntry

SCHEMA = """
CREATE TABLE IF NOT EXISTS items(
  id TEXT PRIMARY KEY,
  url TEXT NOT NULL,
  kind TEXT,
  source TEXT DEFAULT 'instagram',
  owner TEXT DEFAULT '',
  caption TEXT DEFAULT '',
  collection TEXT DEFAULT '',
  saved_at INTEGER DEFAULT 0,
  status TEXT DEFAULT 'queued',
  error TEXT DEFAULT '',
  attempts INTEGER DEFAULT 0,
  added_at INTEGER,
  processed_at INTEGER,
  note TEXT,
  model TEXT,
  tokens_in INTEGER DEFAULT 0,
  tokens_out INTEGER DEFAULT 0,
  cost_usd REAL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS items_status ON items(status, saved_at);
CREATE VIRTUAL TABLE IF NOT EXISTS items_fts USING fts5(
  id UNINDEXED, title, topics, terms, body,
  tokenize = 'unicode61 remove_diacritics 2'
);
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
"""

STOPWORDS = set("""
a about above after again against all also am an and any are aren as at be because been
before being below between both but by can cannot could did do does doing don down during
each few for from further get got had has have having he her here hers herself him himself
his how i if in into is isn it its itself just let lets like me more most my myself no nor
not now of off on once only or other our ours out over own please same she should so some
such than that the their theirs them then there these they this those through to too under
until up very was we were what when where which while who whom why will with would you your
yours yourself yourselves one two use using used make made want need know think thing things
something anything really actually okay ok yes yeah hey hi hello thanks thank tell show give
help way good best new time today yesterday tomorrow claude saved save reel reels video videos
post posts instagram look looking find see say said ask asked try trying work working fix
file files code function app run running build change update add remove write read
""".split())

SHORT_TERMS = {"ai", "ui", "ux", "3d", "ml", "js", "tv", "ps", "pc", "uk", "us", "nyc", "seo", "gym"}

WORD_RE = re.compile(r"[^\W_]+(?:'[^\W_]+)?", re.UNICODE)


def terms_of(text: str) -> list[str]:
    seen: list[str] = []
    for w in WORD_RE.findall((text or "").lower()):
        if (len(w) < 3 and w not in SHORT_TERMS) or w in STOPWORDS or w.isdigit():
            continue
        if w not in seen:
            seen.append(w)
    return seen


SUFFIXES = ("ations", "ation", "ings", "ers", "ing", "ies", "er", "ed", "es", "s")


def stem(w: str) -> str:
    """Tiny suffix stripper so 'footballer' finds 'football' and 'editing' finds 'edit'."""
    for suf in SUFFIXES:
        if w.endswith(suf) and len(w) - len(suf) >= 4:
            return w[: -len(suf)]
    return w


def _fts_query(words: Iterable[str]) -> str:
    parts = []
    for w in words:
        w = stem(w.replace('"', ""))
        parts.append(f'"{w}"*' if len(w) >= 4 else f'"{w}"')  # short words match whole only
    return " OR ".join(parts)


@dataclass
class Hit:
    id: str
    score: float
    matched: list[str]
    item: dict


class Store:
    def __init__(self, path: Path | str):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(self.path), timeout=30)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    # ---------- writing ----------
    def add_saved(self, entries: Iterable[SavedEntry], source: str = "instagram") -> int:
        """Insert new saved posts as queued. Known ones only get missing details filled in."""
        new = 0
        now = int(time.time())
        with self.db:
            for e in entries:
                cur = self.db.execute("SELECT id FROM items WHERE id=?", (e.shortcode,)).fetchone()
                if cur is None:
                    self.db.execute(
                        "INSERT INTO items(id,url,kind,source,owner,caption,collection,saved_at,added_at)"
                        " VALUES(?,?,?,?,?,?,?,?,?)",
                        (e.shortcode, e.url, e.kind, source, e.owner, e.caption, e.collection,
                         e.saved_at, now),
                    )
                    new += 1
                else:
                    self.db.execute(
                        "UPDATE items SET owner=CASE WHEN owner='' THEN ? ELSE owner END,"
                        " caption=CASE WHEN caption='' THEN ? ELSE caption END,"
                        " collection=CASE WHEN collection='' THEN ? ELSE collection END,"
                        " saved_at=MAX(saved_at, ?) WHERE id=?",
                        (e.owner, e.caption, e.collection, e.saved_at, e.shortcode),
                    )
        return new

    def queued(self, limit: int | None = None) -> list[dict]:
        sql = "SELECT * FROM items WHERE status='queued' ORDER BY saved_at DESC, added_at DESC"
        if limit:
            sql += f" LIMIT {int(limit)}"
        return [dict(r) for r in self.db.execute(sql)]

    def requeue_failed(self, max_attempts: int = 3) -> int:
        with self.db:
            return self.db.execute(
                "UPDATE items SET status='queued' WHERE status='failed' AND attempts < ?",
                (max_attempts,),
            ).rowcount

    def mark(self, id: str, status: str, error: str = "") -> None:
        with self.db:
            self.db.execute(
                "UPDATE items SET status=?, error=?, attempts=attempts+1, processed_at=? WHERE id=?",
                (status, error[:500], int(time.time()), id),
            )

    def save_note(self, id: str, note: dict, usage: dict | None = None) -> None:
        usage = usage or {}
        with self.db:
            self.db.execute(
                "UPDATE items SET status='done', error='', note=?, processed_at=?, model=?,"
                " tokens_in=?, tokens_out=?, cost_usd=?, attempts=attempts+1 WHERE id=?",
                (json.dumps(note, ensure_ascii=False), int(time.time()), usage.get("model", ""),
                 usage.get("tokens_in", 0), usage.get("tokens_out", 0), usage.get("cost_usd", 0.0), id),
            )
            self.db.execute("DELETE FROM items_fts WHERE id=?", (id,))
            self.db.execute(
                "INSERT INTO items_fts(id,title,topics,terms,body) VALUES(?,?,?,?,?)",
                (
                    id,
                    note.get("title", ""),
                    " | ".join(note.get("topics", [])),
                    " | ".join(note.get("search_terms", []) + note.get("tools_and_products", [])
                               + note.get("people_and_brands", [])),
                    "\n".join([note.get("summary", ""), *note.get("key_points", []),
                               *note.get("on_screen_text", []), note.get("transcript", ""),
                               note.get("creator", ""), note.get("caption", ""),
                               note.get("collection", "")]),
                ),
            )

    # ---------- reading ----------
    def get(self, id: str) -> dict | None:
        r = self.db.execute("SELECT * FROM items WHERE id=?", (id,)).fetchone()
        return _row(r) if r else None

    def recent(self, days: float = 7, limit: int = 20) -> list[dict]:
        since = int(time.time() - days * 86400)
        rows = self.db.execute(
            "SELECT * FROM items WHERE status='done' AND COALESCE(NULLIF(saved_at,0), added_at) >= ?"
            " ORDER BY COALESCE(NULLIF(saved_at,0), added_at) DESC LIMIT ?",
            (since, limit),
        )
        return [_row(r) for r in rows]

    def processed_since(self, ts: int) -> list[dict]:
        rows = self.db.execute(
            "SELECT * FROM items WHERE status='done' AND processed_at > ? ORDER BY processed_at DESC",
            (ts,),
        )
        return [_row(r) for r in rows]

    def search(self, query: str, limit: int = 5) -> list[Hit]:
        words = terms_of(query)
        if not words:
            return []
        rows = self.db.execute(
            "SELECT id, bm25(items_fts, 0.0, 8.0, 6.0, 5.0, 1.0) AS score,"
            " title || ' ' || topics || ' ' || terms AS head FROM items_fts"
            " WHERE items_fts MATCH ? ORDER BY score LIMIT ?",
            (_fts_query(words), max(limit * 4, 20)),
        ).fetchall()
        hits = []
        for r in rows:
            head = r["head"].lower()
            matched = [w for w in words if re.search(r"\b" + re.escape(stem(w)), head)]
            item = self.get(r["id"])
            if item:
                hits.append(Hit(r["id"], r["score"], matched, item))
        hits.sort(key=lambda h: (-len(h.matched), h.score))
        return hits[:limit]

    def relevant(self, prompt: str, limit: int = 2) -> list[Hit]:
        """Strict match used to pop reels up on their own: two or more of your words hit the
        reel's title, topics or search terms, or a whole multi-word topic appears in what you said."""
        text = (prompt or "").lower()
        out = []
        for h in self.search(prompt, limit=10):
            topics = [t.lower() for t in h.item.get("note", {}).get("topics", [])]
            phrase = any(" " in t and t in text for t in topics)
            if len(h.matched) >= 2 or phrase:
                out.append(h)
        return out[:limit]

    def stats(self) -> dict:
        rows = self.db.execute("SELECT status, COUNT(*) c FROM items GROUP BY status").fetchall()
        s = {r["status"]: r["c"] for r in rows}
        tok = self.db.execute(
            "SELECT COUNT(*) n, SUM(tokens_in) ti, SUM(tokens_out) tout, SUM(cost_usd) cost"
            " FROM items WHERE status='done'"
        ).fetchone()
        s["claude_tokens_in"] = tok["ti"] or 0
        s["claude_tokens_out"] = tok["tout"] or 0
        s["api_equivalent_usd"] = round(tok["cost"] or 0, 4)
        return s

    def get_meta(self, key: str, default: str = "") -> str:
        r = self.db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return r["value"] if r else default

    def set_meta(self, key: str, value: str) -> None:
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (key, value))


def _row(r: sqlite3.Row) -> dict:
    d = dict(r)
    d["note"] = json.loads(d["note"]) if d.get("note") else {}
    return d
