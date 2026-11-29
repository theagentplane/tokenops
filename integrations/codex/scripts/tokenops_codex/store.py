"""Small, local-only settings and aggregate usage store for the Codex plugin."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any


def data_dir() -> Path:
    """Return the plugin data directory, creating it if needed."""
    root = os.environ.get("TOKENOPS_DATA") or os.environ.get("PLUGIN_DATA")
    path = Path(root) if root else Path.home() / ".tokenops" / "codex"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _read(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(path: Path, value: dict[str, Any]) -> None:
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(value, sort_keys=True), encoding="utf-8")
    os.replace(temp, path)


def config() -> dict[str, Any]:
    """Read the plugin configuration."""
    result = _read(data_dir() / "config.json")
    if result.get("mode") not in {"off", "on", "experiment"}:
        result["mode"] = "off"
    return result


def set_mode(mode: str) -> dict[str, Any]:
    """Set saver mode and return the resulting configuration."""
    if mode not in {"off", "on", "experiment"}:
        raise ValueError("mode must be off, on, or experiment")
    result = config()
    result["mode"] = mode
    _write(data_dir() / "config.json", result)
    return result


def _session_path(session_id: str) -> Path:
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", session_id or "unknown")[:128]
    folder = data_dir() / "sessions"
    folder.mkdir(exist_ok=True)
    return folder / f"{safe}.json"


def session(session_id: str) -> dict[str, Any]:
    """Read aggregate state for one Codex session."""
    return _read(_session_path(session_id))


def save_session(session_id: str, state: dict[str, Any]) -> None:
    """Persist aggregate state without transcript or prompt content."""
    _write(_session_path(session_id), state)


def all_sessions() -> list[dict[str, Any]]:
    """Read aggregate session files, skipping malformed entries."""
    folder = data_dir() / "sessions"
    return [_read(path) for path in folder.glob("*.json")] if folder.exists() else []
