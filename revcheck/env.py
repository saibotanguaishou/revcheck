"""Tiny .env loader (no third-party dependency). Existing environment wins."""

from __future__ import annotations

import os
from pathlib import Path


def load_env_file(path: str | os.PathLike | None) -> dict[str, str]:
    """Load KEY=VALUE lines into os.environ without overriding existing variables.

    Supports blank lines, '#' comments and optional single/double quotes.
    """
    loaded: dict[str, str] = {}
    if not path:
        return loaded
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"env file not found: {p}")
    for raw in p.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.lower().startswith("export "):
            line = line[7:].strip()
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if key and key not in os.environ:
            os.environ[key] = value
            loaded[key] = value
    return loaded
