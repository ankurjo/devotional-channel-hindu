#!/usr/bin/env python3
"""
ffmpeg_tools.py

Locating a usable ffmpeg is fiddly enough to be worth sharing between
3_assemble_video.py (which needs it to render) and setup.py (which needs to
tell you up front when it is missing or unusable).

The subtlety is libass: burned-in captions go through ffmpeg's `subtitles`
filter, and that filter only exists when ffmpeg was compiled with libass.
Homebrew's regular `ffmpeg` formula omits it, so `which ffmpeg` succeeding
says nothing about whether captions will actually render.

Stdlib only, so setup.py can import this before any dependency is installed.
"""

import os
import shutil
import subprocess
from pathlib import Path

# Homebrew ships the libass-enabled build as keg-only ffmpeg-full, so it is
# never on PATH. Check those locations before falling back to PATH.
FFMPEG_CANDIDATES = (
    "/opt/homebrew/opt/ffmpeg-full/bin/ffmpeg",  # Homebrew, Apple silicon
    "/usr/local/opt/ffmpeg-full/bin/ffmpeg",     # Homebrew, Intel
)


def has_libass(binary: str) -> bool:
    """True if this ffmpeg build can render burned-in captions."""
    try:
        out = subprocess.run([binary, "-hide_banner", "-version"],
                             capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return False
    return "--enable-libass" in out


def resolve_ffmpeg() -> str:
    """
    First ffmpeg that can actually burn in captions. Set FFMPEG_BINARY to
    override. Falls back to whatever is on PATH so a build without libass
    still returns something usable for callers that do not need subtitles.
    """
    override = os.environ.get("FFMPEG_BINARY")
    if override:
        return override
    for candidate in FFMPEG_CANDIDATES + (shutil.which("ffmpeg"),):
        if candidate and Path(candidate).exists() and has_libass(candidate):
            return candidate
    return shutil.which("ffmpeg") or "ffmpeg"


def resolve_ffprobe() -> str:
    """ffprobe only reads durations here, so any build will do."""
    return os.environ.get("FFPROBE_BINARY") or shutil.which("ffprobe") or "ffprobe"


def libass_fix_hint() -> str:
    """Platform-appropriate advice for getting a libass-enabled ffmpeg."""
    if Path("/opt/homebrew/bin/brew").exists() or Path("/usr/local/bin/brew").exists():
        return "brew install ffmpeg-full  (the regular ffmpeg formula omits libass)"
    return "Install an ffmpeg built with libass (Debian/Ubuntu: apt install ffmpeg)"
