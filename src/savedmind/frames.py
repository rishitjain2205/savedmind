"""Pick the frames worth showing Claude.

One ffmpeg pass decodes the video at a low rate (2 per second by default) straight to the
size Claude will see. A frame is kept when enough of the picture changed since the last
kept frame: a hard cut (after 1s), or new on-screen text / a new step (after min_gap
seconds). Still shots collapse to one frame; a moving camera does not flood the set.
If a long video still has more distinct frames than the budget, the most different ones win.
"""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageChops


@dataclass
class Frame:
    t: float          # seconds into the video
    path: Path
    change: float     # share of pixels that changed vs the previous kept frame (1.0 = first)


def probe(video: Path) -> dict:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type,width,height",
         "-of", "json", str(video)],
        capture_output=True, text=True, check=True,
    ).stdout
    data = json.loads(out)
    v = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), {})
    return {
        "duration": float(data.get("format", {}).get("duration") or 0),
        "width": int(v.get("width") or 0),
        "height": int(v.get("height") or 0),
        "has_audio": any(s.get("codec_type") == "audio" for s in data.get("streams", [])),
    }


def _changed_share(a: Image.Image, b: Image.Image, level: int = 28) -> float:
    """Share of pixels whose colour moved by more than `level` in any channel (colour-only cuts count)."""
    diff = ImageChops.difference(a.resize((48, 85)), b.resize((48, 85)))
    r, g, bl = diff.split()
    hist = ImageChops.lighter(ImageChops.lighter(r, g), bl).histogram()
    return sum(hist[level:]) / (48 * 85)


CUT = 0.5  # half the picture changed: a hard cut to a new shot


def target_size(w0: int, h0: int, height: int = 640) -> tuple[int, int]:
    """Same pixel count for every shape (a 9:16 frame `height` tall, e.g. 360x640), so a square
    or landscape video costs Claude the same tokens per frame. Never upscales."""
    import math

    area = (height * 9 / 16) * height
    scale = min(1.0, math.sqrt(area / (w0 * h0)))
    return max(2, int(w0 * scale) // 2 * 2), max(2, int(h0 * scale) // 2 * 2)


def pick_frames(video: Path, out_dir: Path, height: int = 640, sample_fps: float = 2.0,
                change: float = 0.15, budget: int = 30, min_gap: float = 2.0) -> list[Frame]:
    info = probe(video)
    width, height = target_size(info["width"] or 9, info["height"] or 16, height)
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("*.jpg"):
        old.unlink()

    proc = subprocess.Popen(
        ["ffmpeg", "-v", "error", "-i", str(video), "-vf",
         f"fps={sample_fps},scale={width}:{height}:flags=area", "-f", "rawvideo",
         "-pix_fmt", "rgb24", "-"],
        stdout=subprocess.PIPE,
    )
    size = width * height * 3
    kept: list[tuple[float, Image.Image, float]] = []
    last: Image.Image | None = None
    last_t = 0.0
    i = 0
    assert proc.stdout is not None
    while True:
        buf = proc.stdout.read(size)
        if len(buf) < size:
            break
        img = Image.frombytes("RGB", (width, height), buf)
        t = i / sample_fps
        i += 1
        if last is None:
            kept.append((t, img, 1.0))
            last = img
            continue
        share = _changed_share(last, img)
        gap = t - last_t
        # Hard cuts are kept after 1s; smaller changes (new text, a new step) after min_gap,
        # so a moving camera does not turn every half second into a frame.
        if (share >= CUT and gap >= 1.0) or (share >= change and gap >= min_gap):
            kept.append((t, img, share))
            last, last_t = img, t
    proc.wait()

    if len(kept) > budget:
        first, rest = kept[0], kept[1:]
        rest = sorted(sorted(rest, key=lambda k: -k[2])[: budget - 1], key=lambda k: k[0])
        kept = [first, *rest]

    frames = []
    for n, (t, img, share) in enumerate(kept, 1):
        p = out_dir / f"{n:02d}_{t:06.1f}s.jpg"
        img.save(p, "JPEG", quality=82)
        frames.append(Frame(t, p, round(share, 3)))
    return frames


def prepare_images(files: list[Path], out_dir: Path, height: int = 640) -> list[Frame]:
    """Photo posts: shrink each image the same way as video frames."""
    out_dir.mkdir(parents=True, exist_ok=True)
    frames = []
    for n, f in enumerate(files, 1):
        img = Image.open(f).convert("RGB")
        size = target_size(img.width, img.height, height)
        if size != img.size:
            img = img.resize(size, Image.LANCZOS)
        p = out_dir / f"{n:02d}_image.jpg"
        img.save(p, "JPEG", quality=85)
        frames.append(Frame(0.0, p, 1.0))
    return frames
