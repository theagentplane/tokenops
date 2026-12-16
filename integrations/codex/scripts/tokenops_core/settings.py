"""Local settings and per-session state, in the plugin's data folder.

``$TOKENOPS_DATA``, else the folder the agent gives the plugin (``$CLAUDE_PLUGIN_DATA``,
``$PLUGIN_DATA``), else ``~/.tokenops/<agent>``. Nothing here leaves the machine.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

from . import surface


def data_key() -> str:
    """Where the data folder is, without creating it."""
    s = surface.current()
    d = os.environ.get("TOKENOPS_DATA") or (os.environ.get(s.data_env) if s.data_env else None)
    return d or str(Path.home() / ".tokenops" / s.slug)


def data_dir() -> Path:
    path = Path(data_key())
    path.mkdir(parents=True, exist_ok=True)
    return path


def _read(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write(path: Path, data: dict) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    os.replace(tmp, path)


def read_json(name: str) -> dict:
    return _read(data_dir() / name)


def write_json(name: str, data: dict) -> None:
    _write(data_dir() / name, data)


def load_config() -> dict:
    return _read(data_dir() / "config.json")


def save_config(config: dict) -> None:
    _write(data_dir() / "config.json", config)


def _session_path(session_id: str) -> Path:
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", session_id or "unknown")[:128]
    (data_dir() / "sessions").mkdir(exist_ok=True)
    return data_dir() / "sessions" / f"{safe}.json"


def load_session(session_id: str) -> dict:
    return _read(_session_path(session_id))


def save_session(session_id: str, state: dict) -> None:
    _write(_session_path(session_id), state)


def all_sessions() -> list[dict]:
    folder = data_dir() / "sessions"
    return [_read(p) for p in folder.glob("*.json")] if folder.exists() else []
