"""Local settings and per-session state, in the plugin's data folder.

``$TOKENOPS_DATA``, else the folder the agent gives the plugin (``Surface.data_env``), else ``~/.tokenops/<agent>``. Nothing here leaves the machine.
"""

from __future__ import annotations

import json
import os
import re
import time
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


#: Sections of an agent's settings that say what may run, not what is set up.
_RULES = {"permission", "permissions", "tools", "allowedtools"}


def setup_text(path: str | Path) -> str:
    """An agent's JSON settings file as lowercase text, without its permission rules.

    Plugins look here for savers already set up. A rule such as ``"rtk *": "allow"`` only lets
    TokenOps' own rewrites run, so it must not count as RTK being installed.
    """
    try:
        raw = Path(path).read_text(encoding="utf-8")
    except OSError:
        return ""
    plain = re.sub(r"^\s*//.*$", "", raw, flags=re.MULTILINE)  # .jsonc
    plain = re.sub(r",(\s*[}\]])", r"\1", plain)
    try:
        data = json.loads(plain)
    except ValueError:
        return raw.lower()
    if isinstance(data, dict):
        data = {k: v for k, v in data.items() if k.lower() not in _RULES}
    return json.dumps(data).lower()


def read_json(name: str) -> dict:
    return _read(data_dir() / name)


def write_json(name: str, data: dict) -> None:
    _write(data_dir() / name, data)


def load_config() -> dict:
    data = _read(config_path())
    return data if isinstance(data, dict) else {}


def config_path() -> Path:
    return data_dir() / "config.json"


def config_error() -> str:
    """What is wrong with a settings file edited by hand, or ''. Such a file must not be replaced."""
    try:
        data = json.loads(config_path().read_text(encoding="utf-8"))
    except OSError:
        return ""
    except ValueError as e:
        return f"{config_path()} is not valid JSON ({e}), so saver mode is off until it is fixed."
    return "" if isinstance(data, dict) else f"{config_path()} must hold a JSON object."


def saver_since(config: dict) -> float | None:
    """When saver mode was first turned on, or None if it never was.

    A file from a version that did not record it only has its last save to go by.
    """
    at = config.get("saver_on_at")
    if isinstance(at, (int, float)) and not isinstance(at, bool):
        return float(at)
    try:
        return config_path().stat().st_mtime if config.get("saver") else None
    except OSError:
        return None


def save_config(config: dict) -> None:
    """Save the settings, keeping when saver mode was first turned on (``saver_on_at``)."""
    if "saver_on_at" not in config:
        since = saver_since(load_config()) or (time.time() if config.get("saver") else None)
        if since:
            config["saver_on_at"] = since
    _write(config_path(), config)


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
