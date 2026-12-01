"""Paths and settings. Everything lives in one folder (default ~/.savedmind).

Settings come from <home>/config.json, then SAVEDMIND_* environment variables.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path


def home() -> Path:
    return Path(os.environ.get("SAVEDMIND_HOME", Path.home() / ".savedmind")).expanduser()


@dataclass
class Settings:
    # Claude (runs through your own Claude Code login, so it uses your plan's limit)
    claude_bin: str = "claude"
    model: str = "haiku"            # "sonnet" writes richer notes but uses ~20x more of your limit
    # Stop processing when any Claude usage window is at or above this share (0-1).
    # Keeps your own chats usable while a big backfill runs.
    pause_at_usage: float = 0.7

    # Frames sent to Claude
    frame_height: int = 640          # 360x640 for a 9:16 reel, about 300 tokens per frame
    frame_sample_fps: float = 2.0    # how often we look for a new scene
    frame_change: float = 0.15       # share of pixels that must change to count as a new frame
    frame_min_gap: float = 2.0       # seconds between frames unless it is a hard cut
    frame_budget: int = 30           # most frames sent for one video (long videos keep the most distinct)

    # Speech to text (local, free, offline). "" turns it off.
    whisper_model: str = "small"

    # Where saves come from (besides Google Drive): a folder that Instagram exports land in,
    # e.g. a Google Drive / Dropbox desktop folder. Read on every sync.
    export_folder: str = ""

    # Downloads
    cookies_from_browser: str = ""   # e.g. "chrome": only needed for age/region gated reels
    pause_between_downloads: float = 4.0
    keep_video: bool = False

    # Claude Code hook
    hook_max_items: int = 2

    extra: dict = field(default_factory=dict)

    @property
    def home(self) -> Path:
        return home()

    @property
    def db_path(self) -> Path:
        return self.home / "savedmind.db"

    @property
    def notes_dir(self) -> Path:
        return self.home / "notes"

    @property
    def frames_dir(self) -> Path:
        return self.home / "frames"

    @property
    def work_dir(self) -> Path:
        return self.home / "work"

    @property
    def exports_dir(self) -> Path:
        return self.home / "exports"

    def ensure_dirs(self) -> None:
        for d in (self.home, self.notes_dir, self.frames_dir, self.work_dir, self.exports_dir):
            d.mkdir(parents=True, exist_ok=True)


_ENV_TYPES = {"pause_at_usage": float, "frame_height": int, "frame_sample_fps": float,
              "frame_change": float, "frame_min_gap": float, "frame_budget": int, "pause_between_downloads": float,
              "keep_video": lambda v: v.lower() in ("1", "true", "yes"), "hook_max_items": int}


def load() -> Settings:
    s = Settings()
    cfg = home() / "config.json"
    if cfg.exists():
        data = json.loads(cfg.read_text())
        for k, v in data.items():
            if hasattr(s, k) and k != "extra":
                setattr(s, k, v)
    for k in asdict(s):
        env = os.environ.get(f"SAVEDMIND_{k.upper()}")
        if env is not None and k != "extra":
            setattr(s, k, _ENV_TYPES.get(k, str)(env))
    return s


def save(s: Settings) -> None:
    s.ensure_dirs()
    data = {k: v for k, v in asdict(s).items() if k != "extra"}
    (s.home / "config.json").write_text(json.dumps(data, indent=2))
