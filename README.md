# savedmind

**Save a reel on your phone. Claude remembers it.**

You save useful reels all the time: an editing trick, a recipe, a workout, a tool. Then you
never see them again. savedmind watches every reel you save, writes a short note about it,
and gives those notes to Claude. Next time you talk about that topic, Claude says
*"you saved a reel about this yesterday..."* and uses what was in it.

- **Nothing new to learn:** you keep tapping **Save** in the Instagram app like always.
- **Claude only:** the reel is understood by your own Claude (Claude Code login). There are no
  other AI services and no API keys.
- **Your computer, your data:** notes stay in one folder on your machine. No server, no
  account, no tracking.
- **Old saves too:** the first run goes through everything you ever saved.

## How it works

```
You tap Save on your phone
   │
   ▼
Instagram puts a daily file of your saves in your Google Drive (Meta's official export)
   │
   ▼
savedmind (runs every few hours on your computer)
   1. reads the new file from Drive
   2. downloads each new reel
   3. picks the frames that matter (new scene, new on-screen text)
   4. turns speech into text on your computer (Whisper, offline)
   5. Claude looks at the frames + speech + caption and writes the note
   6. keeps the note and a few small frames, deletes the video
   │
   ▼
Claude Code / Claude Desktop read your notes through the savedmind connector,
and a hook brings up a matching reel by itself while you chat.
```

Why the export? Instagram has no way for apps to see what you saved, and logging in to
Instagram from a script breaks its rules and gets accounts flagged. Meta's own "Export your
information" can send just your **Saved** list to Google Drive **every day**. That is the
official, safe way in, and it works with nothing but the phone. The catch: new saves arrive
about a day later, not instantly.

## What it costs

It runs on your own Claude plan, so it uses your plan's limit. Measured on 15 random
reels (see `bench/`):

| | Haiku (default) | Sonnet |
|---|---|---|
| Claude tokens per reel (median) | ~11k in / ~1.6k out | ~11k in / ~1.7k out |
| Effect on the weekly limit | 5 reels: no visible change | 12 reels: about 2% |
| Time per reel on a laptop | 10-35 s | 15-45 s |
| Note quality | good: exact on-screen text, steps, names | a bit richer storytelling |

Most of the tokens are frames: about 300 per frame, 2 to 30 frames per reel (a still shot is
1 frame, a fast-cut 60 s ad hits the 30 cap). Speech-to-text and frame picking run locally
and cost nothing. Downloads came in at 720x1280 for most reels (360x640 when Instagram only
offers that logged out); 3 of 15 random reels could not be opened (age/region locked, or a
photo hidden when logged out) and were kept as link-only stubs.

The run stops by itself when any of your Claude usage windows passes 70% (`pause_at_usage`),
so a big backfill never locks you out of your own chats. The rest continues on the next run.

## Setup

You need: a computer (macOS, Linux or Windows) with [Claude Code](https://claude.com/claude-code)
logged in, Python 3.10+, and ffmpeg.

### 1. Install

```bash
pipx install "savedmind[all]"      # or: uv tool install "savedmind[all]"
savedmind doctor                   # checks ffmpeg, Claude login, speech-to-text
```

### 2. Turn on Instagram's daily export (on your phone, 2 minutes)

Instagram → **Settings** → **Accounts Center** → **Your information and permissions** →
**Export your information** → **Create export** → pick your account →
**Export to external service** → **Google Drive** → **Customize information**: select only
**Saved** → **Date range: All time** (so old saves come too) → **Format: JSON** (HTML also works) → **Frequency: Daily** → start the export.

The first export holds everything you ever saved. Later ones hold only new saves.

### 3. Let savedmind read that file from Google Drive

savedmind uses **your own** Google Cloud app, so nobody else ever touches your Drive.

1. Go to <https://console.cloud.google.com/>, create a project (any name).
2. **APIs & Services → Library**: enable **Google Drive API**.
3. **APIs & Services → OAuth consent screen**: External, fill the app name and your email,
   add yourself as a test user. Then **Publish app** (otherwise Google logs you out every 7 days;
   publishing an app only you use needs no review, you will just see an "unverified app" warning).
4. **Credentials → Create credentials → OAuth client ID → Desktop app**. Download the JSON.
5. Run:

```bash
savedmind connect-drive ~/Downloads/client_secret_XXXX.json
```

A browser opens; allow read-only Drive access.

*No Google Cloud?* If Google Drive for desktop (or Dropbox) syncs the export folder to your
computer, skip this step and point savedmind at that folder instead:
`savedmind config --set export_folder="~/Library/CloudStorage/GoogleDrive-you@gmail.com/My Drive"` (macOS path; on Windows it is the `G:\My Drive` drive). Or download the export
once by hand and run `savedmind import ~/Downloads/instagram-export.zip`.

### 4. Connect it to Claude and start the timer

```bash
savedmind install      # adds the connector + hooks to Claude Code
savedmind schedule     # runs sync every 3 hours (launchd on macOS; prints cron/Task Scheduler lines elsewhere)
savedmind sync         # first run now (backfill starts, newest saves first)
```

**Claude Desktop:** add this to its MCP settings (`claude_desktop_config.json`):

```json
{ "mcpServers": { "savedmind": { "command": "savedmind", "args": ["mcp"] } } }
```

## Using it

Just chat. When what you say matches a saved reel, Claude sees a short card and can bring it
up. You can also ask directly: *"what did I save about editing?"*, *"show me last week's
saves"*, *"what did that reel actually show?"* (Claude then looks at the stored frames).

```bash
savedmind add https://www.instagram.com/reel/XXXX/   # process one link right now
savedmind search capcut transitions                  # search from the terminal
savedmind show <id>                                  # read one note
savedmind stats                                      # counts and Claude tokens used
savedmind config --set model=sonnet                  # richer notes, more of your limit
savedmind uninstall                                  # removes connector, hooks, timer
```

Notes are plain Markdown files in `~/.savedmind/notes/`. Open them in any editor or Obsidian.

## Settings

`savedmind config` shows them all; `--set key=value` changes one. Main ones:

| Setting | Default | What it does |
|---|---|---|
| `model` | `haiku` | Claude model that writes notes (`sonnet` is richer but uses ~20x more of your limit) |
| `pause_at_usage` | `0.7` | Stop when a Claude usage window is this full |
| `frame_budget` | `30` | Most frames sent for one video |
| `frame_height` | `640` | Frame size sent to Claude (360x640, about 300 tokens each) |
| `whisper_model` | `small` | Speech-to-text model (`""` turns it off; `turbo` is better for Hindi and other languages) |
| `cookies_from_browser` | `""` | e.g. `chrome`, only for age- or region-locked reels |
| `hook_max_items` | `2` | Most reels the hook adds to one message |

## Privacy and rules

- Everything stays in `~/.savedmind/`. Frames and notes never leave your computer except
  inside your own Claude requests.
- Your saved list comes from Meta's official export. Reel videos are downloaded the same way a
  browser shows them, at a slow pace, only the ones you saved, and are deleted after the note
  is written. Use it for your own saves only.
- Speech-to-text is the one step that is not Claude (Claude cannot hear audio). It runs
  offline on your machine.

## The format

Every note follows [saved-item/v1](SPEC.md), an open format with a fixed connector contract,
so other tools can read your notes and other apps can serve them.

## Development

```bash
git clone <repo> && cd savedmind
uv venv && uv pip install -e ".[all,dev]"
pytest
python bench/run_bench.py bench/random15.txt bench/report.json sonnet   # end-to-end benchmark
```

Ideas welcome: TikTok, YouTube Shorts and X bookmarks (same pipeline), a Dropbox source,
Linux/Windows timers. MIT licensed.
