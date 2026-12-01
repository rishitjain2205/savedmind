import json
import os
import stat
import subprocess

import pytest

from savedmind import brain, frames, transcribe
from savedmind.cards import ago
from savedmind.note import build, to_markdown


def _video(path, spec):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", spec, "-pix_fmt", "yuv420p",
                    str(path)], check=True)


def test_static_video_gives_one_frame(tmp_path):
    v = tmp_path / "still.mp4"
    _video(v, "color=c=blue:s=360x640:d=6")
    got = frames.pick_frames(v, tmp_path / "f")
    assert len(got) == 1 and got[0].t == 0


def test_scene_changes_are_kept(tmp_path):
    parts = []
    for i, c in enumerate(["red", "green", "blue", "white"]):
        p = tmp_path / f"{i}.mp4"
        _video(p, f"color=c={c}:s=360x640:d=2")
        parts.append(f"file '{p}'")
    (tmp_path / "list.txt").write_text("\n".join(parts))
    v = tmp_path / "cuts.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i",
                    str(tmp_path / "list.txt"), "-c", "copy", str(v)], check=True)
    got = frames.pick_frames(v, tmp_path / "f")
    assert len(got) == 4
    assert [round(f.t) for f in got] == [0, 2, 4, 6]
    assert got[0].path.exists()


def test_budget_keeps_most_distinct(tmp_path):
    v = tmp_path / "noise.mp4"
    _video(v, "life=s=360x640:mold=10:r=10:ratio=0.5:death_color=#C83232:life_color=#00ff00,trim=duration=20")
    got = frames.pick_frames(v, tmp_path / "f", budget=5, min_gap=0.5)
    assert len(got) == 5 and got[0].t == 0
    assert [f.t for f in got] == sorted(f.t for f in got)


def test_hallucination_filter():
    assert transcribe._looks_hallucinated("9.0.0.0.0.0.0.0.0.0.0.0.0.0.0.0.0.0.0.0.0.0.0.0.0.0")
    assert not transcribe._looks_hallucinated("Tap the clip, then extract the audio and drag it left.")


def test_message_has_labelled_images(tmp_path):
    img = tmp_path / "a.jpg"
    from PIL import Image
    Image.new("RGB", (36, 64)).save(img)
    msg = brain.build_message({"creator": "x", "media_kind": "video", "duration": 12, "url": "u"},
                              [frames.Frame(3.0, img, 1.0)], "(no speech detected)")
    content = msg["message"]["content"]
    assert content[1] == {"type": "text", "text": "Frame 1 at 0:03"}
    assert content[2]["type"] == "image"
    assert "(no speech detected)" in content[0]["text"]


@pytest.fixture
def fake_claude(tmp_path):
    def make(lines):
        p = tmp_path / "claude"
        body = "\n".join(json.dumps(l) for l in lines)
        p.write_text(f"#!/bin/sh\ncat > /dev/null\ncat <<'EOF'\n{body}\nEOF\n")
        p.chmod(p.stat().st_mode | stat.S_IEXEC)
        return str(p)
    return make


def test_run_claude_parses_note_usage_and_limits(fake_claude):
    bin_ = fake_claude([
        {"type": "rate_limit_event", "rate_limit_info": {"status": "allowed",
                                                         "unifiedWindows": {"five_hour": {"utilization": 0.42}}}},
        {"type": "result", "is_error": False, "result": "```json\n{\"title\": \"T\"}\n```",
         "usage": {"input_tokens": 5, "cache_creation_input_tokens": 3000, "cache_read_input_tokens": 100,
                   "output_tokens": 400}, "total_cost_usd": 0.02, "num_turns": 2,
         "modelUsage": {"claude-sonnet-5-5": {}}},
    ])
    r = brain.run_claude({"type": "user"}, "sonnet", bin_)
    assert r.note["title"] == "T" and r.note["kind"] == "other" and r.note["topics"] == []
    assert r.usage["tokens_in"] == 3105 and r.usage["tokens_out"] == 400
    assert r.limits == {"five_hour": 0.42}


def test_run_claude_limit_reached(fake_claude):
    bin_ = fake_claude([
        {"type": "rate_limit_event", "rate_limit_info": {"status": "rejected"}},
        {"type": "result", "is_error": True, "result": "limit"},
    ])
    with pytest.raises(brain.LimitReached):
        brain.run_claude({"type": "user"}, "sonnet", bin_)


def test_markdown_note_round_trip():
    n = build({"id": "X1", "url": "https://www.instagram.com/reel/X1/", "saved_at": 1764400000,
               "collection": "Editing"},
              {"creator": "sam", "media_kind": "video", "duration": 30},
              {"title": "J-cut", "summary": "S", "key_points": ["a"], "topics": ["editing"]},
              {"text": "[0s] hi", "language": "en"}, [{"t": 0.0, "file": "frames/X1/01.jpg"}],
              {"model": "m", "tokens_in": 1, "tokens_out": 2})
    md = to_markdown(n)
    assert md.startswith("---\nschema: \"saved-item/v1\"")
    assert "collection: \"Editing\"" in md and "# J-cut" in md and "../frames/X1/01.jpg" in md


def test_ago():
    import time
    assert ago(time.time() - 3600) == "today"
    assert ago(time.time() - 1.5 * 86400) == "yesterday"
    assert ago("2026-01-05T00:00:00Z") in ("Jan 2026",) or "weeks" in ago("2026-01-05T00:00:00Z")


def test_target_size_same_area_any_shape():
    assert frames.target_size(1080, 1920) == (360, 640)
    w, h = frames.target_size(720, 720)
    assert abs(w * h - 360 * 640) / (360 * 640) < 0.02 and w == h
    assert frames.target_size(200, 300) == (200, 300)  # never upscale
