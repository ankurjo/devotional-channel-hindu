#!/usr/bin/env python3
"""Daily pipeline: generate a verse, narrate it, render a video, upload it.

    python run_daily_pipeline.py --skip-upload      # first run, check the output
    python run_daily_pipeline.py                    # full run (uploads as private)
    python run_daily_pipeline.py --privacy public   # once you trust it

Every run writes to output/<date>/ and leaves the intermediate JSON in place so a
failed step can be inspected and re-run on its own.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import traceback
from pathlib import Path
from typing import Any

from src import history, render_video, synthesize_audio, upload_youtube
from src.config import load_config, load_dotenv, resolve
from src.generate_verse import generate


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)


def run(args: argparse.Namespace) -> int:
    load_dotenv()
    config = load_config()

    if args.privacy:
        config["youtube"]["privacy_status"] = args.privacy

    stamp = dt.datetime.now().strftime("%Y-%m-%d")
    work_dir = resolve(config["paths"]["output_dir"]) / stamp
    work_dir.mkdir(parents=True, exist_ok=True)
    history_file = resolve(config["paths"]["history_file"])

    verse_path = work_dir / "verse.json"
    audio_path = work_dir / "audio.json"
    video_path = work_dir / f"{stamp}.mp4"

    print(f"=== {stamp} — {config['channel']['name']} ===")

    # 1. Verse
    if verse_path.exists() and args.reuse:
        with verse_path.open(encoding="utf-8") as f:
            verse = json.load(f)
        print(f"[generate] reusing {verse['source']}")
    else:
        verse = generate(config, args.topic)
        write_json(verse_path, verse)
        print(f"[generate] {verse['source']}")

    # 2. Narration
    if audio_path.exists() and args.reuse:
        with audio_path.open(encoding="utf-8") as f:
            audio = json.load(f)
        print(f"[audio] reusing {audio['duration']:.1f}s narration")
    else:
        audio = synthesize_audio.build(verse, config, work_dir)
        write_json(audio_path, audio)
        print(f"[audio] {audio['duration']:.1f}s")

    # 3. Video
    render_video.render(audio, config, work_dir, video_path)
    size_mb = video_path.stat().st_size / (1024 * 1024)
    print(f"[render] {video_path} ({size_mb:.1f} MB)")

    # 4. Upload
    entry: dict[str, Any] = {
        "date": stamp,
        "source": verse["source"],
        "topic": verse.get("topic", ""),
        "title": verse["youtube_title"],
        "video_file": str(video_path),
    }

    if args.skip_upload:
        print("[upload] skipped (--skip-upload)")
        entry["video_id"] = None
    else:
        try:
            video_id = upload_youtube.upload(video_path, verse, config)
            entry["video_id"] = video_id
            entry["privacy"] = config["youtube"]["privacy_status"]
            print(f"[upload] https://youtu.be/{video_id} ({entry['privacy']})")
        except Exception as exc:  # noqa: BLE001 — the verse is spent either way
            entry["video_id"] = None
            entry["upload_error"] = str(exc)
            history.append(history_file, entry)
            raise

    history.append(history_file, entry)
    print(f"=== done — {video_path} ===")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--skip-upload", action="store_true", help="Render only, don't publish")
    parser.add_argument("--topic", help="Force a scripture instead of a random pick")
    parser.add_argument(
        "--privacy",
        choices=["private", "unlisted", "public"],
        help="Override youtube.privacy_status for this run",
    )
    parser.add_argument(
        "--reuse",
        action="store_true",
        help="Reuse today's existing verse.json/audio.json instead of regenerating",
    )
    args = parser.parse_args()

    try:
        sys.exit(run(args))
    except Exception as exc:  # noqa: BLE001 — cron needs the reason in the log
        print(f"\n!!! pipeline failed: {exc}", file=sys.stderr)
        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    main()
