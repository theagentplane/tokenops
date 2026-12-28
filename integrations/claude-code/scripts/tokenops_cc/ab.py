"""Session start and session usage in Claude Code: the A/B draw, caveman's rules, the evaluation.

When caveman is on in a session (``on``, or ``ab`` and drawn), its rules load as extra context.
"""

from __future__ import annotations

import json
import os

from tokenops_core import diagnostics, evaluate, mcp_auto, modes

from . import caveman, doctor, guard, keepwarm, rtk, settings, skills

__all__ = ["session_start", "session_usage", "tools"]


def tools() -> dict[str, str]:
    """Whether the savers that need another tool can run, as ``saver status`` shows it."""
    return {"rtk": rtk.status(), "caveman": caveman.status()}


def session_start(payload: dict) -> dict | None:
    out = _savers(payload) or {}
    mcp = short = ""
    if payload.get("source") != "compact":
        cwd = payload.get("cwd") or os.getcwd()
        mcp, short = mcp_auto.at_start(cwd, doctor.mcp_logs), skills.at_start(cwd)
    tip = keepwarm.nudge() if payload.get("source") == "startup" else ""
    note = "\n".join(n for n in (diagnostics.ready_note(), mcp, short, tip) if n)
    if note:
        out["systemMessage"] = note
    return out or None


def _savers(payload: dict) -> dict | None:
    if not settings.load_config().get("saver"):
        return None
    sid = payload.get("session_id") or "unknown"
    ready = {name: status.startswith("on") for name, status in tools().items()}
    modes.start_session(sid, payload.get("transcript_path") or "", ready)
    if not ready["caveman"] or not modes.active("caveman", sid):
        return None
    return {
        "hookSpecificOutput": {
            "hookEventName": "SessionStart",
            "additionalContext": caveman.rules()[:9500],
        }
    }


def _prompts(path: str) -> int:
    """Messages the user typed (not tool results, slash-command output or reminders)."""
    n = 0
    with open(path, encoding="utf-8", errors="ignore") as f:
        for raw in f:
            if '"user"' not in raw:
                continue
            try:
                o = json.loads(raw)
            except ValueError:
                continue
            content = (o.get("message") or {}).get("content")
            is_typed = isinstance(content, str) and not content.startswith("<")
            if o.get("type") == "user" and is_typed and not o.get("isMeta"):
                n += 1
    return n


def session_usage(path: str) -> evaluate.Session | None:
    if not path or not os.path.exists(path):
        return None
    return evaluate.used(guard.calls(path), _prompts(path))
