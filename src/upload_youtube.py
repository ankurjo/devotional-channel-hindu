"""Step 4 — upload the rendered video via the YouTube Data API v3.

Defaults to `private`. Change youtube.privacy_status in config.json only once you
have watched a week of output and trust what the pipeline produces.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build as build_service
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload

from .config import load_config, load_dotenv, resolve

SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]
TITLE_LIMIT = 100
DESCRIPTION_LIMIT = 5000


def get_credentials() -> Credentials:
    """Load cached OAuth credentials, refreshing or running the consent flow as needed.

    The first run opens a browser, so do it by hand before handing this to cron.
    """
    client_secret = resolve(os.environ.get("YOUTUBE_CLIENT_SECRET_FILE", "client_secret.json"))
    token_file = resolve(os.environ.get("YOUTUBE_TOKEN_FILE", "token.json"))

    creds: Credentials | None = None
    if token_file.exists():
        creds = Credentials.from_authorized_user_file(str(token_file), SCOPES)

    if creds and creds.valid:
        return creds

    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
    else:
        if not client_secret.exists():
            raise RuntimeError(
                f"No OAuth client secret at {client_secret}. Download one (type: Desktop app) "
                "from the Google Cloud console and point YOUTUBE_CLIENT_SECRET_FILE at it."
            )
        flow = InstalledAppFlow.from_client_secrets_file(str(client_secret), SCOPES)
        creds = flow.run_local_server(port=0)

    token_file.parent.mkdir(parents=True, exist_ok=True)
    token_file.write_text(creds.to_json(), encoding="utf-8")
    return creds


def build_description(verse: dict[str, Any], config: dict[str, Any]) -> str:
    hashtags = list(config["youtube"]["tags"]) + list(verse.get("hashtags", []))
    seen: set[str] = set()
    ordered: list[str] = []
    for tag in hashtags:
        cleaned = tag.strip().lstrip("#").replace(" ", "")
        if cleaned and cleaned.lower() not in seen:
            seen.add(cleaned.lower())
            ordered.append(cleaned)

    body = (
        f"{verse['youtube_description']}\n\n"
        f"स्रोत: {verse['source']}\n\n"
        + " ".join(f"#{t}" for t in ordered[:15])
    )
    return body[:DESCRIPTION_LIMIT]


def upload(video_path: Path, verse: dict[str, Any], config: dict[str, Any]) -> str:
    yt = config["youtube"]
    youtube = build_service("youtube", "v3", credentials=get_credentials())

    body = {
        "snippet": {
            "title": verse["youtube_title"][:TITLE_LIMIT],
            "description": build_description(verse, config),
            # YouTube caps keyword tags at 500 characters total, so keep this short.
            "tags": (list(yt["tags"]) + list(verse.get("hashtags", [])))[:15],
            "categoryId": yt["category_id"],
            "defaultLanguage": config["channel"]["language"],
            "defaultAudioLanguage": config["channel"]["language"],
        },
        "status": {
            "privacyStatus": yt["privacy_status"],
            "selfDeclaredMadeForKids": yt["made_for_kids"],
        },
    }

    media = MediaFileUpload(str(video_path), chunksize=4 * 1024 * 1024, resumable=True)
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)

    response = None
    while response is None:
        try:
            status, response = request.next_chunk()
        except HttpError as exc:
            # 5xx and 429 are transient for resumable uploads; anything else is real.
            if exc.resp.status in (429, 500, 502, 503, 504):
                print(f"[upload] transient {exc.resp.status}, retrying chunk")
                continue
            raise
        if status:
            print(f"[upload] {int(status.progress() * 100)}%")

    return response["id"]


def main() -> None:
    parser = argparse.ArgumentParser(description="Upload a rendered video to YouTube.")
    parser.add_argument("--video", required=True, type=Path)
    parser.add_argument("--verse", required=True, type=Path)
    parser.add_argument("--privacy", choices=["private", "unlisted", "public"])
    args = parser.parse_args()

    load_dotenv()
    config = load_config()
    if args.privacy:
        config["youtube"]["privacy_status"] = args.privacy

    with args.verse.open(encoding="utf-8") as f:
        verse = json.load(f)

    video_id = upload(args.video, verse, config)
    print(f"[upload] https://youtu.be/{video_id} ({config['youtube']['privacy_status']})")


if __name__ == "__main__":
    main()
