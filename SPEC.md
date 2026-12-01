# saved-item/v1

The open format savedmind writes for every saved post. Any tool can read it: other AI
apps, note apps, scripts, or a different implementation of the same idea.

Each item exists twice with the same fields:

- **JSON** in the `note` column of `savedmind.db` (what tools read)
- **Markdown** at `notes/<id>.md`: YAML front matter plus readable sections (what people read)

Frames are stored as small JPEGs at `frames/<id>/NN_<seconds>s.jpg`, paths relative to the
data folder. The video itself is deleted after processing.

## Fields

| Field | Type | Meaning |
|---|---|---|
| `schema` | string | Always `"saved-item/v1"` |
| `id` | string | Platform id (Instagram shortcode) |
| `source` | string | `"instagram"` (others later: `"tiktok"`, `"youtube"`, `"x"`) |
| `url` | string | Canonical link |
| `creator` | string | Username, no `@` |
| `creator_name` | string | Display name, if known |
| `caption` | string | Post caption as published |
| `collection` | string | The user's saved collection, if any |
| `saved_at` | string | When the user saved it, ISO 8601 UTC (from the export) |
| `posted_at` | string | When it was posted, ISO 8601 UTC |
| `media_kind` | string | `"video"` or `"image"` |
| `duration` | number | Seconds (videos) |
| `title` | string | Specific title, at most 12 words |
| `kind` | string | `tutorial`, `tips`, `recipe`, `review`, `story`, `comedy`, `music`, `dance`, `motivation`, `news`, `ad`, `vlog`, `sports`, `other` |
| `summary` | string | 2 to 4 sentences |
| `key_points` | string[] | Steps or takeaways with exact details |
| `on_screen_text` | string[] | Important text shown in the video, verbatim |
| `spoken_language` | string | Language spoken, or `none` / `music only` |
| `people_and_brands` | string[] | |
| `tools_and_products` | string[] | |
| `places` | string[] | |
| `topics` | string[] | 3 to 8 short topic phrases |
| `search_terms` | string[] | Words someone might use later when this helps (synonyms, broader categories, other languages) |
| `why_saved` | string | Most likely reason the user saved it |
| `scenes` | {t: number, what: string}[] | One line per distinct moment |
| `quality_flags` | string[] | Known problems, e.g. `music only`, `text too small` |
| `transcript` | string | Speech, with `[Ns]` time marks, from local Whisper |
| `transcript_language` | string | Language code Whisper detected |
| `frames` | {t: number, file: string}[] | Stored frames |
| `processed` | {model, tokens_in, tokens_out, at} | How the note was made |

Items that could not be opened (deleted, private, region-locked) keep `schema`, `id`,
`source`, `url`, `creator`, `caption`, `collection`, `saved_at` and add
`unavailable` (the reason).

## Compatibility rules

- New optional fields may be added in v1. Readers must ignore fields they do not know.
- Removing or changing the meaning of a field means `saved-item/v2`.

## Connector (MCP) contract

Implementations that serve saved items to AI apps should expose these tools:

| Tool | Arguments | Returns |
|---|---|---|
| `search_saved` | `query: string, limit?: int` | Short text cards, best first |
| `recent_saves` | `days?: int, limit?: int` | Cards, newest first |
| `get_saved` | `id: string` | The full Markdown note |
| `look_at_frames` | `id: string, max_frames?: int` | Frames as images, spread across the video |
| `saved_stats` | none | Counts |
