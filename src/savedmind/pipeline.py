"""Turn queued saved posts into notes: download, frames, speech, Claude, store, clean up."""

from __future__ import annotations

import os
import random
import shutil
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import brain, frames as framesmod, note as notemod, transcribe
from .config import Settings
from .exports import normalize_url, SavedEntry
from .fetch import FetchError, download
from .store import Store


@dataclass
class Report:
    done: list[str] = field(default_factory=list)
    unavailable: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    paused_reason: str = ""
    details: list[dict] = field(default_factory=list)


@contextmanager
def single_run(home: Path):
    """Only one sync at a time (a scheduled run and a manual run must not overlap)."""
    home.mkdir(parents=True, exist_ok=True)
    fh = open(home / ".lock", "a+")
    try:
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        fh.close()
        raise RuntimeError("another savedmind run is already working") from None
    try:
        yield
    finally:
        fh.close()


def entry_for_url(url: str) -> SavedEntry:
    n = normalize_url(url)
    if not n:
        raise ValueError(f"not an Instagram post link: {url}")
    code, clean, kind = n
    return SavedEntry(code, clean, kind, saved_at=int(time.time()))


def process_item(item: dict, s: Settings, store: Store, log: Callable[[str], None] = print) -> dict:
    """Process one queued item. Returns a detail dict for reporting."""
    work = s.work_dir / item["id"]
    detail: dict = {"id": item["id"], "url": item["url"]}
    t0 = time.time()
    try:
        media = download(item["url"], item["id"], work, s.cookies_from_browser)
    except FetchError as e:
        if e.kind in ("gated", "unavailable"):
            store.mark(item["id"], "unavailable", str(e))
            stub = notemod.stub(item, str(e))
            notemod.write_markdown(stub, s.notes_dir)
            detail.update(status="unavailable", reason=str(e)[:160])
        else:
            store.mark(item["id"], "failed", str(e))
            detail.update(status="failed", reason=str(e)[:160])
        shutil.rmtree(work, ignore_errors=True)
        return detail
    detail["download_s"] = round(time.time() - t0, 1)
    detail.update(media_kind=media.kind, width=media.width, height=media.height,
                  size_mb=round(media.size_bytes / 1e6, 2), format=media.format_note,
                  duration=media.duration)

    frame_dir = s.frames_dir / item["id"]
    t1 = time.time()
    if media.kind == "video":
        info = framesmod.probe(media.files[0])
        media.duration = media.duration or info["duration"]
        detail["duration"] = media.duration
        picked = framesmod.pick_frames(media.files[0], frame_dir, s.frame_height, s.frame_sample_fps,
                                       s.frame_change, s.frame_budget, s.frame_min_gap)
    else:
        info = {"has_audio": False}
        picked = framesmod.prepare_images(media.files, frame_dir, s.frame_height)
    detail["frames"] = len(picked)
    detail["frames_s"] = round(time.time() - t1, 1)

    transcript = None
    if media.kind != "video":
        transcript_text = "(photo post, no audio)"
    elif not info.get("has_audio"):
        transcript_text = "(the video has no audio)"
    elif not s.whisper_model or not transcribe.available():
        transcript_text = "(speech-to-text is off)"
    else:
        t2 = time.time()
        try:
            tr = transcribe.transcribe(media.files[0], s.whisper_model)
        except Exception as e:  # noqa: BLE001  speech is a bonus; never lose the reel over it
            log(f"    speech-to-text failed: {e}")
            tr = None
        if tr is None:
            transcript_text = "(speech-to-text failed)"
        else:
            transcript = {"text": tr.text, "language": tr.language, "speech_s": tr.seconds_of_speech}
            transcript_text = tr.text or "(no speech detected)"
            detail["speech_s"] = tr.seconds_of_speech
        detail["transcribe_s"] = round(time.time() - t2, 1)

    meta = {"creator": media.creator or item.get("owner", ""), "creator_name": media.creator_name,
            "url": item["url"], "media_kind": media.kind, "duration": media.duration,
            "caption": media.caption or item.get("caption", ""), "collection": item.get("collection", "")}
    try:
        res = brain.understand(meta, picked, transcript_text, s.model, s.claude_bin, s.work_dir)
    except brain.LimitReached:
        raise
    except brain.BrainError as e:
        store.mark(item["id"], "failed", str(e))
        detail.update(status="failed", reason=str(e)[:160])
        return detail
    finally:
        if not s.keep_video:
            shutil.rmtree(work, ignore_errors=True)

    frame_list = [{"t": f.t, "file": str(f.path.relative_to(s.home))} for f in picked]
    full = notemod.build(item, {**meta, "posted_at": media.posted_at}, res.note, transcript,
                         frame_list, res.usage)
    store.save_note(item["id"], full, res.usage)
    notemod.write_markdown(full, s.notes_dir)
    detail.update(status="done", title=full.get("title", ""), usage=res.usage, limits=res.limits,
                  total_s=round(time.time() - t0, 1))
    return detail


def run_queue(s: Settings, store: Store, limit: int | None = None,
              log: Callable[[str], None] = print) -> Report:
    report = Report()
    store.requeue_failed()
    items = store.queued(limit)
    for n, item in enumerate(items):
        if n:
            time.sleep(s.pause_between_downloads * random.uniform(0.7, 1.3))
        log(f"[{n + 1}/{len(items)}] {item['url']}")
        try:
            d = process_item(item, s, store, log)
        except brain.LimitReached:
            report.paused_reason = "Claude usage limit reached; the rest waits for the next run"
            log(report.paused_reason)
            break
        report.details.append(d)
        getattr(report, d["status"]).append(item["id"])
        if d["status"] == "done":
            u = d["usage"]
            log(f"    done: {d['title']} | {d['frames']} frames | {u['tokens_in']} in / "
                f"{u['tokens_out']} out tokens")
            win, busy = max(d.get("limits", {}).items(), key=lambda kv: kv[1], default=("", 0))
            if busy >= s.pause_at_usage:
                label = win.replace("_", " ").replace("seven day", "weekly").replace("five hour", "5-hour")
                report.paused_reason = (f"Claude {label} usage at {busy:.0%} (pause_at_usage "
                                        f"{s.pause_at_usage:.0%}); the rest waits for the next run")
                log(report.paused_reason)
                break
        else:
            log(f"    {d['status']}: {d.get('reason', '')}")
    return report
