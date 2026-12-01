"""Connect savedmind to Claude Code, and run sync on a timer."""

from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import sys
import time
from pathlib import Path

from . import config

MARK = "savedmind hook"


def _py() -> str:
    return sys.executable


def claude_settings_path() -> Path:
    return Path.home() / ".claude" / "settings.json"


def install_claude(hooks: bool = True) -> list[str]:
    done = []
    claude = shutil.which("claude")
    if claude:
        subprocess.run([claude, "mcp", "remove", "--scope", "user", "savedmind"],
                       capture_output=True)
        r = subprocess.run([claude, "mcp", "add", "--scope", "user", "savedmind", "--", _py(), "-m",
                            "savedmind", "mcp"], capture_output=True, text=True)
        done.append("connector added to Claude Code" if r.returncode == 0
                    else f"could not add connector: {r.stderr.strip()[:200]}")
    else:
        done.append("Claude Code not found on PATH; add the connector by hand (see README)")
    if hooks:
        p = claude_settings_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        data = json.loads(p.read_text()) if p.exists() else {}
        if p.exists():
            shutil.copy(p, p.with_suffix(f".json.bak-savedmind-{int(time.time())}"))
        h = data.setdefault("hooks", {})
        for event, kind in (("UserPromptSubmit", "prompt"), ("SessionStart", "session")):
            groups = [g for g in h.get(event, []) if MARK not in json.dumps(g)]
            groups.append({"hooks": [{"type": "command", "timeout": 10,
                                      "command": f'"{_py()}" -m savedmind hook {kind}'}]})
            h[event] = groups
        p.write_text(json.dumps(data, indent=2))
        done.append(f"hooks added to {p}")
    return done


def uninstall_claude() -> list[str]:
    done = []
    claude = shutil.which("claude")
    if claude:
        subprocess.run([claude, "mcp", "remove", "--scope", "user", "savedmind"], capture_output=True)
        done.append("connector removed")
    p = claude_settings_path()
    if p.exists():
        data = json.loads(p.read_text())
        for event, groups in list(data.get("hooks", {}).items()):
            data["hooks"][event] = [g for g in groups if MARK not in json.dumps(g)]
            if not data["hooks"][event]:
                del data["hooks"][event]
        p.write_text(json.dumps(data, indent=2))
        done.append("hooks removed")
    return done


LABEL = "io.github.savedmind.sync"


def schedule(every_hours: float = 3) -> str:
    s = config.load()
    s.ensure_dirs()
    logs = s.home / "logs"
    logs.mkdir(exist_ok=True)
    cmd = [_py(), "-m", "savedmind", "sync"]
    path_dirs = {str(Path(p).parent) for p in (shutil.which("claude"), shutil.which("ffmpeg")) if p}
    path = ":".join([*sorted(path_dirs), "/usr/local/bin", "/usr/bin", "/bin"])
    system = platform.system()
    if system == "Darwin":
        plist = Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"
        args = "".join(f"<string>{a}</string>" for a in cmd)
        plist.write_text(f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>Label</key><string>{LABEL}</string>
<key>ProgramArguments</key><array>{args}</array>
<key>StartInterval</key><integer>{int(every_hours * 3600)}</integer>
<key>RunAtLoad</key><true/>
<key>Nice</key><integer>10</integer>
<key>EnvironmentVariables</key><dict><key>PATH</key><string>{path}</string>
<key>SAVEDMIND_HOME</key><string>{s.home}</string></dict>
<key>StandardOutPath</key><string>{logs / 'sync.log'}</string>
<key>StandardErrorPath</key><string>{logs / 'sync.log'}</string>
</dict></plist>
""")
        uid = os.getuid()
        subprocess.run(["launchctl", "bootout", f"gui/{uid}", str(plist)], capture_output=True)
        r = subprocess.run(["launchctl", "bootstrap", f"gui/{uid}", str(plist)], capture_output=True,
                           text=True)
        if r.returncode != 0:
            return f"wrote {plist} but launchctl said: {r.stderr.strip()}"
        return f"sync runs every {every_hours:g}h (and at login); log: {logs / 'sync.log'}"
    line = " ".join(f'"{a}"' for a in cmd)
    if system == "Linux":
        return ("Add this line with `crontab -e`:\n"
                f"0 */{int(every_hours)} * * * PATH={path} SAVEDMIND_HOME={s.home} nice {line} "
                f">> {logs / 'sync.log'} 2>&1")
    return ("Run this once in PowerShell:\n"
            f'schtasks /Create /SC HOURLY /MO {int(every_hours)} /TN savedmind /TR "{line}"')


def unschedule() -> str:
    if platform.system() != "Darwin":
        return "Remove the cron line / scheduled task you added."
    plist = Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"
    subprocess.run(["launchctl", "bootout", f"gui/{os.getuid()}", str(plist)], capture_output=True)
    plist.unlink(missing_ok=True)
    return "timer removed"
