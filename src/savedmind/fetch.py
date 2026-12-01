"""Download a saved post. Videos through yt-dlp; photo posts through Instagram's public embed page."""

from __future__ import annotations

import html
import re
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")


class _QuietLog:
    """yt-dlp prints errors itself; we already report them, so keep its output silent."""

    def debug(self, msg): pass
    def info(self, msg): pass
    def warning(self, msg): pass
    def error(self, msg): pass


class FetchError(Exception):
    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind  # "gated" | "unavailable" | "transient"


@dataclass
class Media:
    kind: str                       # "video" or "image"
    files: list[Path]
    creator: str = ""               # @username
    creator_name: str = ""
    caption: str = ""
    duration: float = 0.0
    posted_at: int = 0
    width: int = 0
    height: int = 0
    size_bytes: int = 0
    format_note: str = ""
    extra: dict = field(default_factory=dict)


def _classify(msg: str) -> str:
    m = msg.lower()
    if "no video in this post" in m:
        return "photo"
    if any(s in m for s in ("isn't available to everyone", "certain audiences", "login required",
                            "age-restricted", "age restricted", "private", "restricted")):
        return "gated"
    if any(s in m for s in ("404", "not available", "unavailable", "does not exist", "removed",
                            "page isn't available")):
        return "unavailable"
    return "transient"


def download(url: str, shortcode: str, workdir: Path, cookies_from_browser: str = "") -> Media:
    from yt_dlp import YoutubeDL
    from yt_dlp.utils import DownloadError

    workdir.mkdir(parents=True, exist_ok=True)
    opts = {
        "outtmpl": str(workdir / f"{shortcode}.%(ext)s"),
        # 720p is plenty: frames go to Claude at 360x640, and text stays sharp at the source size.
        "format": "bv*[height<=1280]+ba/b[height<=1280]/bv*+ba/b",
        "merge_output_format": "mp4",
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "retries": 3,
        "logger": _QuietLog(),
    }
    if cookies_from_browser:
        opts["cookiesfrombrowser"] = (cookies_from_browser,)
    try:
        with YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
    except DownloadError as e:
        kind = _classify(str(e))
        if kind == "photo":
            return download_photo(shortcode, workdir)
        raise FetchError(kind, str(e).replace("ERROR: ", "")) from e

    downloads = info.get("requested_downloads") or []
    path = Path(downloads[0]["filepath"]) if downloads else next(workdir.glob(f"{shortcode}.*"))
    return Media(
        kind="video",
        files=[path],
        creator=info.get("channel") or info.get("uploader_id") or "",
        creator_name=info.get("uploader") or "",
        caption=info.get("description") or "",
        duration=float(info.get("duration") or 0),
        posted_at=int(info.get("timestamp") or 0),
        width=int(info.get("width") or 0),
        height=int(info.get("height") or 0),
        size_bytes=path.stat().st_size,
        format_note=str(info.get("format") or ""),
        extra={"likes": info.get("like_count"), "comments": info.get("comment_count")},
    )


PREVIEW_UA = "facebookexternalhit/1.1"  # what link previews use; Instagram answers with og: tags


def _get(url: str, ua: str = UA) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": ua, "Accept-Language": "en-US,en"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


def download_photo(shortcode: str, workdir: Path) -> Media:
    """Photo or carousel post: read the public embed page (first image + caption)."""
    workdir.mkdir(parents=True, exist_ok=True)
    try:
        page = _get(f"https://www.instagram.com/p/{shortcode}/embed/captioned/").decode("utf-8", "replace")
    except Exception as e:  # noqa: BLE001
        raise FetchError("transient", f"embed page failed: {e}") from e
    srcs = re.findall(r'class="EmbeddedMediaImage"[^>]*?src="([^"]+)"', page)
    if not srcs:
        srcs = re.findall(r'<img[^>]+class="[^"]*EmbeddedMediaImage[^"]*"[^>]*src="([^"]+)"', page)
    if not srcs:
        return _photo_from_preview(shortcode, workdir)
    files = []
    for i, src in enumerate(dict.fromkeys(html.unescape(s) for s in srcs)):
        p = workdir / f"{shortcode}_{i:02d}.jpg"
        p.write_bytes(_get(src))
        files.append(p)
    creator = ""
    m = re.search(r'class="UsernameText"[^>]*>([^<]+)<', page)
    if m:
        creator = html.unescape(m.group(1)).strip()
    caption = ""
    m = re.search(r'<div class="Caption">(.*?)<div class="CaptionComments">', page, re.S)
    if m:
        caption = html.unescape(re.sub(r"<[^>]+>", " ", m.group(1)))
        caption = re.sub(r"\s+", " ", caption).strip()
        if creator and caption.startswith(creator):
            caption = caption[len(creator):].strip()
    return Media(kind="image", files=files, creator=creator, caption=caption,
                 size_bytes=sum(f.stat().st_size for f in files))


def _meta(page: str, prop: str) -> str:
    m = re.search(rf'<meta (?:property|name)="{prop}" content="([^"]*)"', page)
    return html.unescape(m.group(1)) if m else ""


def _photo_from_preview(shortcode: str, workdir: Path) -> Media:
    """Second path for photo posts: the link-preview version of the post page (og: tags)."""
    try:
        page = _get(f"https://www.instagram.com/p/{shortcode}/", PREVIEW_UA).decode("utf-8", "replace")
    except Exception as e:  # noqa: BLE001
        raise FetchError("transient", f"post page failed: {e}") from e
    img = _meta(page, "og:image")
    if not img:
        raise FetchError("unavailable", "Instagram shows no picture for this post when logged out")
    p = workdir / f"{shortcode}_00.jpg"
    p.write_bytes(_get(img))
    # og:description looks like: '530K likes, 1,794 comments - someuser on September 17, 2025: "caption"'
    desc = _meta(page, "og:description")
    creator, caption = "", ""
    m = re.search(r" - ([A-Za-z0-9_.]+) on [^:]+: \"?(.*?)\"?\.?$", desc, re.S)
    if m:
        creator, caption = m.group(1), m.group(2)
    else:
        caption = _meta(page, "og:title")
    return Media(kind="image", files=[p], creator=creator, caption=caption.strip(),
                 size_bytes=p.stat().st_size, extra={"note": "first image only (link preview)"})
