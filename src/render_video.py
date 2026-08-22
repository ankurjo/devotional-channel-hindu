"""Step 3 — render the narration over a background image with burned-in captions.

Captions are written as an ASS subtitle file rather than drawtext filters: libass
handles Devanagari shaping and line wrapping, drawtext does not.
"""

from __future__ import annotations

import argparse
import json
import random
import shutil
import subprocess
from pathlib import Path
from typing import Any

from . import backgrounds, ffmpeg_tools
from .config import load_config, load_dotenv, resolve

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp"}


def ass_timestamp(seconds: float) -> str:
    seconds = max(0.0, seconds)
    hours, rem = divmod(seconds, 3600)
    minutes, secs = divmod(rem, 60)
    return f"{int(hours)}:{int(minutes):02d}:{secs:05.2f}"


def escape_ass_text(text: str) -> str:
    return text.replace("\\", "\\\\").replace("\n", "\\N").replace("{", "(").replace("}", ")")


def write_ass(sections: list[dict[str, Any]], config: dict[str, Any], out_path: Path) -> None:
    video = config["video"]
    width, height = video["width"], video["height"]
    font_name = video.get("font_name") or "Kohinoor Devanagari"
    # Caption size scales with the frame so the same config works vertical or wide.
    font_size = max(28, int(min(width, height) * 0.052))
    margin_v = int(height * 0.12)

    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Verse,{font_name},{int(font_size * 1.12)},&H00E8F0FF,&H000000FF,&H00201040,&H96000000,0,0,0,0,100,100,0,0,1,3,2,2,{int(width * 0.07)},{int(width * 0.07)},{margin_v},1
Style: Body,{font_name},{font_size},&H00FFFFFF,&H000000FF,&H00201040,&H96000000,0,0,0,0,100,100,0,0,1,3,2,2,{int(width * 0.08)},{int(width * 0.08)},{margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""

    lines = [header]
    for section in sections:
        style = "Verse" if section["kind"] == "verse" else "Body"
        text = escape_ass_text(section["caption_text"])
        lines.append(
            f"Dialogue: 0,{ass_timestamp(section['start'])},"
            f"{ass_timestamp(section['end'])},{style},,0,0,0,,"
            f"{{\\fad(350,350)}}{text}"
        )

    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def pick_background(config: dict[str, Any]) -> Path | None:
    bg_dir = resolve(config["video"]["background_dir"])
    images = sorted(p for p in bg_dir.iterdir()
                    if p.suffix.lower() in IMAGE_SUFFIXES) if bg_dir.is_dir() else []
    if not images:
        # Never fall back to a flat colour on a first run — generate art.
        created = backgrounds.ensure_backgrounds(bg_dir)
        if created:
            print(f"[render] generated {created} background(s) in {bg_dir}")
        images = sorted(p for p in bg_dir.iterdir()
                        if p.suffix.lower() in IMAGE_SUFFIXES)
    return random.choice(images) if images else None


def build_filter(config: dict[str, Any], has_image: bool, total_frames: int) -> str:
    video = config["video"]
    width, height, fps = video["width"], video["height"], video["fps"]

    if has_image and video["zoom"]:
        # Oversample before zoompan; zooming a frame-sized input looks soft and jitters.
        stages = [
            f"scale={width * 2}:{height * 2}:force_original_aspect_ratio=increase",
            f"crop={width * 2}:{height * 2}",
            (
                f"zoompan=z='min(1+0.00035*on,1.12)'"
                f":x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
                f":d={total_frames}:s={width}x{height}:fps={fps}"
            ),
        ]
    elif has_image:
        stages = [
            f"scale={width}:{height}:force_original_aspect_ratio=increase",
            f"crop={width}:{height}",
        ]
    else:
        stages = [f"scale={width}:{height}"]

    stages += [
        "setsar=1",
        # Darken so light backgrounds don't swallow the caption text. The ASS
        # style already carries a 3px outline and a shadow, so this only needs
        # to take the edge off — 0.35 crushed the artwork to near-greyscale.
        f"drawbox=x=0:y=0:w={width}:h={height}:color=black@{video.get('dim', 0.18)}:t=fill",
        "subtitles=captions.ass",
        "format=yuv420p",
    ]
    return ",".join(stages)


def render(
    audio_manifest: dict[str, Any],
    config: dict[str, Any],
    work_dir: Path,
    out_path: Path,
) -> Path:
    ffmpeg_bin = ffmpeg_tools.resolve_ffmpeg()
    if shutil.which("ffmpeg") is None and not Path(ffmpeg_bin).exists():
        raise RuntimeError("ffmpeg must be on PATH — `brew install ffmpeg`.")
    if not ffmpeg_tools.has_libass(ffmpeg_bin):
        # Captions go through the subtitles filter, which only exists in a
        # libass build. Homebrew's regular ffmpeg formula omits it.
        raise RuntimeError(
            "This ffmpeg has no libass, so captions cannot be burned in — "
            + ffmpeg_tools.libass_fix_hint()
        )

    video = config["video"]
    fps = video["fps"]
    duration = float(audio_manifest["duration"])
    total_frames = max(1, int(duration * fps) + fps)

    ass_path = work_dir / "captions.ass"
    write_ass(audio_manifest["sections"], config, ass_path)

    background = pick_background(config)
    narration = Path(audio_manifest["narration_file"]).resolve()

    cmd: list[str] = [ffmpeg_bin, "-y", "-loglevel", "error"]
    if background is not None:
        cmd += ["-loop", "1", "-framerate", str(fps), "-i", str(background.resolve())]
    else:
        # No background art yet — fall back to a deep indigo so a first run still works.
        print("[render] no background images found; using a solid colour")
        cmd += [
            "-f", "lavfi",
            "-i", f"color=c=0x1A0E2E:s={video['width']}x{video['height']}:r={fps}",
        ]
    cmd += ["-i", str(narration)]

    cmd += [
        "-filter_complex", f"[0:v]{build_filter(config, background is not None, total_frames)}[v]",
        "-map", "[v]",
        "-map", "1:a",
        "-t", f"{duration:.3f}",
        "-c:v", "libx264",
        "-preset", "medium",
        "-crf", "20",
        "-r", str(fps),
        "-c:a", "aac",
        "-b:a", video["audio_bitrate"],
        "-movflags", "+faststart",
        str(out_path.resolve()),
    ]

    # Run inside work_dir so the subtitles filter takes a bare filename — ffmpeg
    # filter arguments treat ':' and '\' as syntax, which absolute paths trip over.
    subprocess.run(cmd, check=True, cwd=work_dir)
    return out_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Render the daily video.")
    parser.add_argument("--audio", required=True, type=Path, help="audio.json from step 2")
    parser.add_argument("--work-dir", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path, help="Output .mp4 path")
    args = parser.parse_args()

    load_dotenv()
    config = load_config()
    with args.audio.open(encoding="utf-8") as f:
        manifest = json.load(f)

    path = render(manifest, config, args.work_dir, args.out)
    print(f"[render] -> {path}")


if __name__ == "__main__":
    main()
