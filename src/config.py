"""Config and .env loading, shared by every pipeline step."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent


def load_dotenv(path: Path | None = None) -> None:
    """Minimal .env loader so the project has no python-dotenv dependency.

    Existing environment variables always win, which keeps cron/n8n overrides working.
    """
    env_path = path or (ROOT / ".env")
    if not env_path.exists():
        return
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def load_config(path: Path | None = None) -> dict[str, Any]:
    cfg_path = path or (ROOT / "config.json")
    with cfg_path.open(encoding="utf-8") as f:
        config: dict[str, Any] = json.load(f)
    return config


def resolve(path_str: str) -> Path:
    """Resolve a config path relative to the project root, not the caller's cwd."""
    p = Path(path_str)
    return p if p.is_absolute() else (ROOT / p)


def require_env(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise RuntimeError(
            f"{name} is not set. Copy .env.example to .env and fill it in."
        )
    return value
