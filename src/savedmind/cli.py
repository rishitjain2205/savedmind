"""savedmind command line."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

from . import config, exports, pipeline
from .cards import card
from .store import Store


def _ctx():
    s = config.load()
    s.ensure_dirs()
    return s, Store(s.db_path)


def cmd_add(a):
    s, st = _ctx()
    new = st.add_saved([pipeline.entry_for_url(u) for u in a.urls], source="instagram")
    print(f"queued {new} new")
    if not a.queue_only:
        with pipeline.single_run(s.home):
            _print_report(pipeline.run_queue(s, st))


def cmd_import(a):
    s, st = _ctx()
    entries = exports.read_export(a.path)
    new = st.add_saved(entries)
    print(f"found {len(entries)} saved posts, {new} new (queued). Run `savedmind process` or wait for sync.")


def collect(s, st, log=print) -> int:
    """Pull new saves from Google Drive and the export folder into the queue."""
    new = 0
    if (s.home / "google_token.json").exists():
        from . import drive

        seen = drive.load_seen(st.get_meta(drive.SEEN_KEY))
        files = drive.pull_exports(s.home, s.exports_dir, seen)
        st.set_meta(drive.SEEN_KEY, drive.dump_seen(seen))
        for f in files:
            new += st.add_saved(exports.read_export(f))
        log(f"google drive: {len(files)} new export files")
    if s.export_folder and Path(s.export_folder).expanduser().exists():
        new += st.add_saved(exports.read_export(s.export_folder))
    log(f"{new} new saved posts queued")
    return new


def cmd_sync(a):
    s, st = _ctx()
    try:
        with pipeline.single_run(s.home):
            collect(s, st)
            _print_report(pipeline.run_queue(s, st, a.limit))
    except RuntimeError as e:
        print(e)


def cmd_process(a):
    s, st = _ctx()
    with pipeline.single_run(s.home):
        _print_report(pipeline.run_queue(s, st, a.limit))


def _print_report(r: pipeline.Report):
    print(f"done {len(r.done)}, could not open {len(r.unavailable)}, failed {len(r.failed)}")
    if r.paused_reason:
        print("paused:", r.paused_reason)


def cmd_search(a):
    _, st = _ctx()
    hits = st.search(" ".join(a.query), limit=a.limit)
    print("\n\n".join(card(h.item) for h in hits) if hits else "no matches")


def cmd_show(a):
    s, st = _ctx()
    item = st.get(a.id)
    if not item:
        sys.exit(f"no saved post {a.id}")
    md = s.notes_dir / f"{a.id}.md"
    print(md.read_text() if md.exists() else card(item, "full"))


def cmd_stats(a):
    _, st = _ctx()
    print(json.dumps(st.stats(), indent=2))


def cmd_mcp(a):
    from .mcp_server import run

    run()


def cmd_hook(a):
    from .hooks import main

    main(a.kind)


def cmd_install(a):
    from .install import install_claude

    for line in install_claude(hooks=not a.no_hooks):
        print("-", line)


def cmd_uninstall(a):
    from .install import uninstall_claude, unschedule

    for line in uninstall_claude():
        print("-", line)
    print("-", unschedule())


def cmd_schedule(a):
    from .install import schedule

    print(schedule(a.every))


def cmd_connect_drive(a):
    from . import drive

    s, _ = _ctx()
    print("connected Google Drive:", drive.connect(s.home, Path(a.client_secret)))


def cmd_config(a):
    s = config.load()
    for kv in a.set or []:
        k, _, v = kv.partition("=")
        if not hasattr(s, k):
            sys.exit(f"unknown setting {k}")
        cur = getattr(s, k)
        setattr(s, k, type(cur)(v) if not isinstance(cur, bool) else v.lower() in ("1", "true", "yes"))
    if a.set:
        config.save(s)
    from dataclasses import asdict

    print(json.dumps({k: v for k, v in asdict(s).items() if k != "extra"}, indent=2))


def cmd_doctor(a):
    from . import transcribe

    s = config.load()
    ok = True

    def check(name, good, hint="", optional=False):
        nonlocal ok
        if not optional:
            ok &= bool(good)
        print(("OK   " if good else "MISS ") + name + ("" if good else f"  -> {hint}"))

    check("ffmpeg", shutil.which("ffmpeg"), "install ffmpeg (brew/apt/winget install ffmpeg)")
    check("claude (Claude Code)", shutil.which(s.claude_bin), "install Claude Code and log in")
    if shutil.which(s.claude_bin):
        r = subprocess.run([s.claude_bin, "-p", "say ok", "--safe-mode", "--tools", "",
                            "--no-session-persistence", "--model", "haiku"],
                           capture_output=True, text=True, timeout=120)
        check("claude login works", r.returncode == 0, "run `claude` once and log in")
    eng = transcribe.engine()
    check(f"speech to text ({eng or 'none'})", eng or not s.whisper_model,
          "pip install 'savedmind[audio]' (or mlx-whisper on Apple Silicon)")
    check("google drive connected", (s.home / "google_token.json").exists(),
          "optional: savedmind connect-drive <client_secret.json>", optional=True)
    print("data folder:", s.home)
    sys.exit(0 if ok else 1)


def main(argv=None):
    p = argparse.ArgumentParser(prog="savedmind", description="Your saved reels, understood by Claude.")
    sub = p.add_subparsers(dest="cmd", required=True)

    x = sub.add_parser("add", help="add reel links and process them now")
    x.add_argument("urls", nargs="+")
    x.add_argument("--queue-only", action="store_true")
    x.set_defaults(f=cmd_add)

    x = sub.add_parser("import", help="queue every saved post in an Instagram export (zip/folder/json)")
    x.add_argument("path")
    x.set_defaults(f=cmd_import)

    x = sub.add_parser("sync", help="pull new saves (Google Drive, export folder) and process them")
    x.add_argument("--limit", type=int)
    x.set_defaults(f=cmd_sync)

    x = sub.add_parser("process", help="process what is queued")
    x.add_argument("--limit", type=int)
    x.set_defaults(f=cmd_process)

    x = sub.add_parser("search", help="search your saved reels")
    x.add_argument("query", nargs="+")
    x.add_argument("--limit", type=int, default=5)
    x.set_defaults(f=cmd_search)

    x = sub.add_parser("show", help="show one note")
    x.add_argument("id")
    x.set_defaults(f=cmd_show)

    sub.add_parser("stats", help="counts and Claude usage").set_defaults(f=cmd_stats)
    sub.add_parser("mcp", help="run the MCP connector (stdio)").set_defaults(f=cmd_mcp)

    x = sub.add_parser("hook", help="Claude Code hook entry point")
    x.add_argument("kind", choices=["prompt", "session"])
    x.set_defaults(f=cmd_hook)

    x = sub.add_parser("install", help="add the connector and hooks to Claude Code")
    x.add_argument("--no-hooks", action="store_true")
    x.set_defaults(f=cmd_install)
    sub.add_parser("uninstall", help="remove connector, hooks and timer").set_defaults(f=cmd_uninstall)

    x = sub.add_parser("schedule", help="run sync on a timer")
    x.add_argument("--every", type=float, default=3, help="hours (default 3)")
    x.set_defaults(f=cmd_schedule)

    x = sub.add_parser("connect-drive", help="connect Google Drive with your own OAuth client")
    x.add_argument("client_secret")
    x.set_defaults(f=cmd_connect_drive)

    x = sub.add_parser("config", help="show or change settings")
    x.add_argument("--set", nargs="*", metavar="KEY=VALUE")
    x.set_defaults(f=cmd_config)

    sub.add_parser("doctor", help="check that everything is installed").set_defaults(f=cmd_doctor)

    a = p.parse_args(argv)
    a.f(a)
