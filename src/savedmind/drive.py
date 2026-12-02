"""Read Instagram's daily "Saved" export from Google Drive.

Instagram (Accounts Center -> Export your information -> Export to external service ->
Google Drive, Saved only, JSON or HTML, daily) drops a folder like
  instagram-<user>-<date>-<random>/your_instagram_activity/saved/saved_posts.json
into your Drive every day. We search Drive for those JSON files (and zips), download the ones
we have not read yet, and hand them to exports.read_export.

You use your own Google Cloud OAuth client (see README), so no third party ever sees your
Drive. Scope: drive.readonly (read only).
"""

from __future__ import annotations

import io
import json
import re
from pathlib import Path

SCOPES = ["https://www.googleapis.com/auth/drive.readonly"]
SEEN_KEY = "drive_seen_files"
MAX_BYTES = 500 * 1024 * 1024  # a Saved-only export is small; anything huge is not ours


def _creds(home: Path, client_secret: Path | None = None, interactive: bool = False):
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    token = home / "google_token.json"
    creds = Credentials.from_authorized_user_file(str(token), SCOPES) if token.exists() else None
    if creds and creds.valid:
        return creds
    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
        token.write_text(creds.to_json())
        return creds
    if not interactive:
        raise RuntimeError("Google Drive is not connected. Run: savedmind connect-drive <client_secret.json>")
    from google_auth_oauthlib.flow import InstalledAppFlow

    secret = client_secret or home / "google_client_secret.json"
    flow = InstalledAppFlow.from_client_secrets_file(str(secret), SCOPES)
    creds = flow.run_local_server(port=0, open_browser=True)
    token.write_text(creds.to_json())
    token.chmod(0o600)
    return creds


def connect(home: Path, client_secret: Path) -> str:
    home.mkdir(parents=True, exist_ok=True)
    dest = home / "google_client_secret.json"
    dest.write_text(Path(client_secret).expanduser().read_text())
    dest.chmod(0o600)
    creds = _creds(home, dest, interactive=True)
    from googleapiclient.discovery import build

    about = build("drive", "v3", credentials=creds).about().get(fields="user(emailAddress)").execute()
    return about["user"]["emailAddress"]


def pull_exports(home: Path, dest: Path, seen: set[str]) -> list[Path]:
    """Download export files not seen before. Returns local paths (json or zip)."""
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaIoBaseDownload

    svc = build("drive", "v3", credentials=_creds(home), cache_discovery=False)
    # Only files in your own Drive ('me' in owners): files other people share with you are
    # never read, so nobody can slip fake "saves" into your notes.
    own = " and 'me' in owners and trashed = false"
    queries = [
        "(name = 'saved_posts.json' or name = 'saved_posts.html')" + own,
        "(name = 'saved_collections.json' or name = 'saved_collections.html')" + own,
        "name contains 'instagram' and mimeType = 'application/zip'" + own,
    ]
    got: list[Path] = []
    for q in queries:
        token = None
        while True:
            resp = svc.files().list(q=q, fields="nextPageToken, files(id,name,createdTime,size)",
                                    orderBy="createdTime", pageSize=100, pageToken=token).execute()
            for f in resp.get("files", []):
                if f["id"] in seen or int(f.get("size") or 0) > MAX_BYTES:
                    continue
                safe = re.sub(r"[^A-Za-z0-9._-]", "_", Path(f["name"]).name)[:80]
                fid = re.sub(r"[^A-Za-z0-9_-]", "", f["id"])
                out = dest / f"{f['createdTime'][:10]}_{fid}_{safe}"
                buf = io.FileIO(out, "wb")
                dl = MediaIoBaseDownload(buf, svc.files().get_media(fileId=f["id"]))
                done = False
                while not done:
                    _, done = dl.next_chunk()
                buf.close()
                seen.add(f["id"])
                got.append(out)
            token = resp.get("nextPageToken")
            if not token:
                break
    return got


def load_seen(raw: str) -> set[str]:
    return set(json.loads(raw)) if raw else set()


def dump_seen(seen: set[str]) -> str:
    return json.dumps(sorted(seen))
