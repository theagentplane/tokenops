"""MCP servers that never start: Claude Code's own record of each start.

Claude Code writes one file per server and session, ``<cache>/<project>/mcp-logs-<server>/
<time>.jsonl``. A file with ``Successfully connected`` is a start that worked; one with only
``connection failed`` or an ``error`` is a start that did not; a file with neither says nothing.
A server whose last ``STARTS`` starts all failed is failing, and the last file says why.

No other agent's logs were found to record a failed start per server (checked 2026-12-21 in
Codex, Gemini CLI, Copilot CLI, opencode and Antigravity), so only Claude Code has this.
"""

from __future__ import annotations

import calendar
import glob
import json
import os
import re
import sys
import time
from dataclasses import dataclass

from . import overhead, surface

STARTS = 10
RECENT_DAYS = 7  # a server not started lately was removed or is off already

_FAILED = re.compile(r"connection failed after \d+ms: (.*)", re.DOTALL)
_MESSAGE = re.compile(r'"message"\s*:\s*"([^"]+)"')


@dataclass
class Failing:
    name: str  # as the log folder spells it: ``claude-ai-Notion``
    starts: int
    why: str


def _root() -> str:
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~/AppData/Local")
        return os.path.join(base, "claude-cli-nodejs", "Cache")
    if sys.platform == "darwin":
        return os.path.expanduser("~/Library/Caches/claude-cli-nodejs")
    base = os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache")
    return os.path.join(base, "claude-cli-nodejs")


def _files() -> dict[str, list[str]]:
    """Server, as its folder spells it: its start files, newest first."""
    out: dict[str, list[str]] = {}
    if surface.current().slug != "claude-code":
        return out
    for path in glob.glob(os.path.join(_root(), "*", "mcp-logs-*", "*.jsonl")):
        name = os.path.basename(os.path.dirname(path))[len("mcp-logs-") :]
        out.setdefault(name, []).append(path)
    for paths in out.values():
        paths.sort(key=os.path.basename, reverse=True)
    return out


def _started(path: str) -> float:
    try:
        stamp = time.strptime(os.path.basename(path)[:19], "%Y-%m-%dT%H-%M-%S")
    except ValueError:
        return 0.0
    return float(calendar.timegm(stamp))


def reason(text: str) -> str:
    """One short line from an error: the message inside it, where it wraps one."""
    m = _MESSAGE.search(text)
    text = " ".join((m[1] if m else text).split())
    return text if len(text) <= 120 else text[:117] + "..."


def _outcome(path: str) -> str | None:
    """'' when the start worked, why it failed, or None when the file does not say."""
    why = None
    try:
        with open(path, encoding="utf-8", errors="ignore") as f:
            for raw in f:
                try:
                    o = json.loads(raw)
                except ValueError:
                    continue
                if not isinstance(o, dict):
                    continue
                said = str(o.get("debug") or "")
                if "Successfully connected" in said:
                    return ""
                m = _FAILED.search(said)
                if m:
                    why = reason(m[1])
                elif o.get("error") and why is None:
                    why = reason(str(o["error"]))
    except OSError:
        return None
    return why


def failing(starts: int = STARTS) -> list[Failing]:
    """The servers whose last ``starts`` starts all failed, by name."""
    out = []
    for name, paths in sorted(_files().items()):
        if _started(paths[0]) < time.time() - RECENT_DAYS * 86400:
            continue
        failed: list[str] = []
        for path in paths:
            why = _outcome(path)
            if why is None:
                continue
            if not why:
                break
            failed.append(why)
            if len(failed) == starts:
                out.append(Failing(name, starts, failed[0]))
                break
    return out


def first_start(names: list[str]) -> float:
    """When a server with any of ``names`` first started, as far as the files go back, or 0."""
    keys = {overhead.same(n) for n in names}
    seen = [_started(p[-1]) for n, p in _files().items() if overhead.same(n) in keys]
    return min((t for t in seen if t), default=0.0)
