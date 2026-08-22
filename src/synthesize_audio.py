"""Step 2 — turn each narration section into audio and stitch one track.

Each section is synthesized separately so we get its exact duration, which is what
lets render_video.py place captions without word-level timing data from the TTS.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

from .config import load_config, load_dotenv

SILENCE_SAMPLE_RATE = 24000


def ffprobe_duration(path: Path) -> float:
    result = subprocess.run(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return float(result.stdout.strip())


async def _edge_synthesize(text: str, out_path: Path, tts: dict[str, Any]) -> None:
    import edge_tts

    communicate = edge_tts.Communicate(
        text,
        tts["voice"],
        rate=tts["rate"],
        pitch=tts["pitch"],
    )
    await communicate.save(str(out_path))


def _google_synthesize(text: str, out_path: Path, tts: dict[str, Any]) -> None:
    from google.cloud import texttospeech

    client = texttospeech.TextToSpeechClient()
    response = client.synthesize_speech(
        input=texttospeech.SynthesisInput(text=text),
        voice=texttospeech.VoiceSelectionParams(
            language_code="hi-IN", name=tts["google_voice"]
        ),
        audio_config=texttospeech.AudioConfig(
            audio_encoding=texttospeech.AudioEncoding.MP3,
            speaking_rate=0.9,
        ),
    )
    out_path.write_bytes(response.audio_content)


def synthesize_section(text: str, out_path: Path, tts: dict[str, Any]) -> None:
    provider = tts["provider"]
    if provider == "edge":
        asyncio.run(_edge_synthesize(text, out_path, tts))
    elif provider == "google":
        _google_synthesize(text, out_path, tts)
    else:
        raise ValueError(f"Unknown tts.provider {provider!r} — use 'edge' or 'google'.")

    if not out_path.exists() or out_path.stat().st_size == 0:
        raise RuntimeError(f"TTS produced no audio for section -> {out_path}")


def concat_with_gaps(clips: list[Path], gap: float, out_path: Path) -> None:
    """Join clips with `gap` seconds of silence between them.

    Uses the concat *filter* rather than the demuxer so clips that differ in sample
    rate or channel layout still join cleanly.
    """
    cmd: list[str] = ["ffmpeg", "-y", "-loglevel", "error"]
    for clip in clips:
        cmd += ["-i", str(clip)]

    silence_index = len(clips)
    if gap > 0 and len(clips) > 1:
        cmd += [
            "-f", "lavfi",
            "-t", str(gap),
            "-i", f"anullsrc=r={SILENCE_SAMPLE_RATE}:cl=mono",
        ]

    parts: list[str] = []
    for i in range(len(clips)):
        parts.append(f"[{i}:a]")
        if gap > 0 and i < len(clips) - 1:
            parts.append(f"[{silence_index}:a]")

    filter_complex = (
        "".join(parts)
        + f"concat=n={len(parts)}:v=0:a=1[out]"
    )
    cmd += [
        "-filter_complex", filter_complex,
        "-map", "[out]",
        "-ar", str(SILENCE_SAMPLE_RATE),
        "-ac", "1",
        str(out_path),
    ]
    subprocess.run(cmd, check=True)


def build(verse: dict[str, Any], config: dict[str, Any], work_dir: Path) -> dict[str, Any]:
    if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
        raise RuntimeError("ffmpeg and ffprobe must be on PATH — `brew install ffmpeg`.")

    tts = config["tts"]
    gap = float(tts["section_gap_seconds"])
    clips_dir = work_dir / "audio"
    clips_dir.mkdir(parents=True, exist_ok=True)

    clips: list[Path] = []
    timeline: list[dict[str, Any]] = []
    cursor = 0.0

    for i, section in enumerate(verse["sections"]):
        clip_path = clips_dir / f"section_{i:02d}.mp3"
        synthesize_section(section["spoken_text"], clip_path, tts)
        duration = ffprobe_duration(clip_path)

        timeline.append(
            {
                "kind": section["kind"],
                "caption_text": section["caption_text"],
                "start": round(cursor, 3),
                "end": round(cursor + duration, 3),
            }
        )
        clips.append(clip_path)
        cursor += duration
        if i < len(verse["sections"]) - 1:
            cursor += gap

    narration = work_dir / "narration.mp3"
    concat_with_gaps(clips, gap, narration)
    total = ffprobe_duration(narration)

    max_duration = float(config["video"]["max_duration_seconds"])
    if total > max_duration:
        print(
            f"[audio] WARNING narration is {total:.1f}s, over the "
            f"{max_duration:.0f}s target — the video will exceed it."
        )

    return {
        "narration_file": str(narration),
        "duration": round(total, 3),
        "sections": timeline,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Synthesize narration audio for a verse.")
    parser.add_argument("--verse", required=True, type=Path)
    parser.add_argument("--work-dir", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path, help="Where to write audio.json")
    args = parser.parse_args()

    load_dotenv()
    config = load_config()
    with args.verse.open(encoding="utf-8") as f:
        verse = json.load(f)

    manifest = build(verse, config, args.work_dir)
    with args.out.open("w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    print(f"[audio] {manifest['duration']:.1f}s -> {manifest['narration_file']}")


if __name__ == "__main__":
    main()
