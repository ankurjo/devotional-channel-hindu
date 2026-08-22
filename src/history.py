"""Tracks which verses have already been published so the API doesn't repeat itself."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def load(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    try:
        with path.open(encoding="utf-8") as f:
            data = json.load(f)
    except json.JSONDecodeError:
        # A truncated history is not worth failing a run over — start fresh but
        # keep the corrupt file around for inspection.
        path.rename(path.with_suffix(".corrupt.json"))
        return []
    return data if isinstance(data, list) else []


def recent_sources(path: Path, limit: int) -> list[str]:
    entries = load(path)
    sources = [e.get("source", "") for e in entries if e.get("source")]
    return sources[-limit:]


def append(path: Path, entry: dict[str, Any]) -> None:
    entries = load(path)
    entries.append(entry)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(entries, f, ensure_ascii=False, indent=2)
    tmp.replace(path)
