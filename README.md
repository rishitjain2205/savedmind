<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/brand/logo-light.svg">
  <img src="docs/brand/logo-dark.svg" width="400" alt="savedmind">
</picture>

Save a reel on your phone. Claude remembers it.

Every reel you save gets watched, understood and written into a note, by your own Claude.<br>
Next time you talk about that topic, Claude says *"you saved a reel about this yesterday"* and uses what it showed.

[![Stars](https://img.shields.io/github/stars/rishitjain2205/savedmind?style=flat)](https://github.com/rishitjain2205/savedmind/stargazers)
![Python](https://img.shields.io/badge/python-%E2%89%A53.10-blue)
![Runs in](https://img.shields.io/badge/runs%20in-Claude%20Code%20%7C%20Claude%20Desktop-ff4d6d)
![AI](https://img.shields.io/badge/AI-only%20your%20own%20Claude-ff9f1c)
[![License: MIT](https://img.shields.io/badge/license-MIT-17131f)](LICENSE)

<img src="docs/demo.gif" width="720" alt="Tap Save on a reel, savedmind turns it into a note, and Claude brings it up in a later chat">

Tap **Save** in Instagram like always. savedmind picks the reel up from your daily export, keeps the frames that matter, turns the speech into text on your computer, and your Claude writes the note. ([Full launch video](docs/launch.mp4))

</div>

## Quick start

savedmind is built to be set up by Claude. In Claude Code, say:

```text
Install https://github.com/rishitjain2205/savedmind and set it up for my Instagram saves.
```

Or do it yourself (you need [Claude Code](https://claude.com/claude-code) logged in, Python 3.10+ and ffmpeg):

```bash
pipx install "savedmind[all] @ git+https://github.com/rishitjain2205/savedmind"
savedmind doctor        # checks ffmpeg, Claude login, speech-to-text
savedmind install       # adds the connector + hooks to Claude Code
savedmind schedule      # checks for new saves every 3 hours
```

Then turn on Instagram's daily export (2 minutes, on your phone) and connect Google Drive. Both are in [Setup](#setup).

## What it does

| Step | Where | What happens |
|---|---|---|
| **Save** | Your phone | You tap Save in the Instagram app. Nothing new to install, nothing to share. |
| **Collect** | Google Drive | Meta's official "Export your information" puts your Saved list in your Drive every day. The first export holds every save you ever made. |
| **Watch** | Your computer | Downloads each new reel, keeps only the frames that change (new scene, new on-screen text), turns speech into text offline with Whisper. |
| **Understand** | Your Claude | Claude reads the frames, transcript and caption and writes a note: summary, steps, on-screen text, tools, places, people. |
| **Remember** | Your computer | Notes and a few small frames in `~/.savedmind/`, searchable. The video is deleted. |
| **Recall** | Any Claude chat | A hook adds a matching reel to Claude's context when you talk about the topic; the connector lets Claude search and look at the frames. |

## What it understands

| Reel type | Examples | What ends up in the note |
|---|---|---|
| Tutorial with on-screen text | Editing tricks, code tips, app how-tos | Every step and the exact text on screen |
| Talking head | Advice, explainers, reviews | What was said, the main points, names and tools mentioned |
| Recipe | 30-second cooking reels | Ingredients, amounts and steps, from both speech and captions |
| Music only, no speech | Travel, workouts, aesthetic edits | What is shown, places, moves, text overlays |
| Photo and carousel posts | Infographics, quotes, screenshots | The image text and caption |
| Hindi, Hinglish and other languages | Most Indian creator reels | Transcript in the original language, note in English |
| Private, age or region locked | Some brand and adult content | A link-only note, marked "could not open" |

## How it works

![savedmind pipeline](docs/flow/savedmind-flow.svg)

1. **Collect:** read the newest export from your Drive (only files you own) and queue every save not seen before, newest first.
2. **Watch:** download at up to 720p, sample at 2 frames a second, keep a frame on a hard cut or when 15% of the picture changes, at most 30 frames.
3. **Listen:** voice activity detection first, so music-only reels skip Whisper; lines that look like Whisper hallucinations are dropped.
4. **Understand:** one call to your own Claude (`claude -p`, Haiku by default) with the frames, transcript and caption. Reel content is fenced as untrusted data, so a reel cannot give Claude instructions.
5. **Recall:** SQLite full-text search with Claude-written search terms; the hook only fires on a strong match and never repeats a reel in one chat.

## What it costs

It runs on your own Claude plan. No API keys and no other AI services. Measured on 15 random reels (see `bench/`):

| | Haiku (default) | Sonnet |
|---|---|---|
| Claude tokens per reel (median) | ~11k in / ~1.6k out | ~11k in / ~1.7k out |
| Effect on the weekly limit | 5 reels: no visible change | 12 reels: about 2% |
| Time per reel on a laptop | 10-35 s | 15-45 s |
| Note quality | good: exact on-screen text, steps, names | a bit richer storytelling |

Most tokens are frames (about 300 each). A still shot is 1 frame; a fast-cut 60 s ad hits the 30 cap. Speech-to-text and frame picking run locally and cost nothing.

**It never locks you out.** A run stops by itself when any of your Claude usage windows passes 70% (`pause_at_usage`) and picks up on the next run, so even a backfill of hundreds of saves spreads out over days.

## Setup

### 1. Turn on Instagram's daily export (on your phone)

Instagram → **Settings** → **Accounts Center** → **Your information and permissions** → **Export your information** → **Create export** → pick your account → **Export to external service** → **Google Drive** → **Customize information**: select only **Saved** → **Date range: All time** → **Format: JSON** (HTML also works) → **Frequency: Daily** → start the export.

Pick only **Saved**. A full export would also copy your messages into Drive every day.

### 2. Let savedmind read that file from Google Drive

savedmind uses **your own** Google Cloud app, so nobody else ever touches your Drive.

1. Go to <https://console.cloud.google.com/> and create a project (any name).
2. **APIs & Services → Library**: enable **Google Drive API**.
3. **APIs & Services → OAuth consent screen**: External, app name and your email, add yourself as a test user. Then **Publish app** (otherwise Google logs you out every 7 days; an app only you use needs no review).
4. **Credentials → Create credentials → OAuth client ID → Desktop app**. Download the JSON.
5. Run `savedmind connect-drive ~/Downloads/client_secret_XXXX.json` and allow read-only Drive access.

*No Google Cloud?* If Google Drive for desktop syncs the export folder to your computer, point savedmind at it instead: `savedmind config --set export_folder="<that folder>"`. Or download an export once and run `savedmind import ~/Downloads/instagram-export.zip`.

### 3. Start

```bash
savedmind sync          # first run now: the backfill starts, newest saves first
```

**Claude Desktop:** add this to `claude_desktop_config.json`:

```json
{ "mcpServers": { "savedmind": { "command": "savedmind", "args": ["mcp"] } } }
```

## Using it

Just chat. When what you say matches a saved reel, Claude brings it up. You can also ask: *"what did I save about editing?"*, *"show me last week's saves"*, *"what did that reel actually show?"* (Claude then looks at the stored frames).

```bash
savedmind add https://www.instagram.com/reel/XXXX/   # process one link now
savedmind search capcut transitions                  # search from the terminal
savedmind show <id>                                  # read one note
savedmind stats                                      # counts and Claude tokens used
savedmind config --set model=sonnet                  # richer notes, more of your limit
savedmind uninstall                                  # removes connector, hooks and timer
```

Notes are plain Markdown in `~/.savedmind/notes/`. Open them in any editor or Obsidian.

<details>
<summary>All settings</summary>

`savedmind config` shows them; `--set key=value` changes one.

| Setting | Default | What it does |
|---|---|---|
| `model` | `haiku` | Claude model that writes notes (`sonnet` is richer, uses much more of your limit) |
| `pause_at_usage` | `0.7` | Stop when a Claude usage window is this full |
| `frame_budget` | `30` | Most frames sent for one video |
| `frame_height` | `640` | Frame size sent to Claude (360x640, about 300 tokens each) |
| `whisper_model` | `small` | Speech-to-text model (`""` turns it off; `turbo` is better for Hindi and other languages) |
| `cookies_from_browser` | `""` | e.g. `chrome`, only for age or region locked reels |
| `hook_max_items` | `2` | Most reels the hook adds to one message |

</details>

## FAQ

<details>
<summary>Why the daily export instead of reading Instagram directly?</summary>

Instagram has no way for apps to see what you saved, and logging in to Instagram from a script breaks its rules and gets accounts flagged. Meta's own export is the official way in and works with nothing but your phone. The catch: new saves arrive about a day later, not instantly.

</details>

<details>
<summary>Will this eat my Claude limit?</summary>

About 11k tokens a reel on Haiku. In our test, 5 reels made no visible change to the weekly limit. And a run always stops at 70% of any usage window, so your own chats come first.

</details>

<details>
<summary>Does any of my data leave my computer?</summary>

Only inside your own Claude requests, the same as when you chat. There is no server, account or tracking. Drive access is read-only and only reads files you own.

</details>

<details>
<summary>Can a reel trick Claude into doing something?</summary>

Reel text is passed to Claude inside a fence with a random id the reel cannot guess, marked as untrusted data, and the note writer is told to flag instructions aimed at AI instead of following them.

</details>

<details>
<summary>Why is speech-to-text not Claude?</summary>

Claude cannot hear audio. Whisper runs offline on your machine (mlx-whisper on Apple Silicon, faster-whisper elsewhere), so it costs nothing and sends nothing anywhere.

</details>

<details>
<summary>TikTok, YouTube Shorts, X bookmarks?</summary>

Same pipeline, different source. Contributions welcome: a source only has to produce saved-item links ([SPEC.md](SPEC.md)).

</details>

## Docs

- [SPEC.md](SPEC.md): the saved-item/v1 note format and the connector contract, so other tools can read your notes
- [bench/](bench/): the 15-reel benchmark, reports and how to rerun it
- [docs/flow/savedmind-flow.svg](docs/flow/savedmind-flow.svg): the pipeline diagram

## Development

```bash
git clone https://github.com/rishitjain2205/savedmind && cd savedmind
uv venv && uv pip install -e ".[all,dev]"
pytest
python bench/run_bench.py bench/random15.txt bench/report.json sonnet   # end-to-end benchmark
```

## Credits

Built on [yt-dlp](https://github.com/yt-dlp/yt-dlp), [ffmpeg](https://ffmpeg.org), [Whisper](https://github.com/openai/whisper) via [mlx-whisper](https://github.com/ml-explore/mlx-examples) and [faster-whisper](https://github.com/SYSTRAN/faster-whisper), [Silero VAD](https://github.com/snakers4/silero-vad) and the [Model Context Protocol](https://modelcontextprotocol.io).

The launch video was made in [Remotion](https://www.remotion.dev) from shot-by-shot breakdowns made with [rea-video](https://github.com/JuneYaooo/rea-video).

MIT licensed. Not affiliated with Instagram, Meta or Anthropic.
