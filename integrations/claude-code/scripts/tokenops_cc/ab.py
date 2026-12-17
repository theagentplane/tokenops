"""Saver A/B in Claude Code: the core's test (``tokenops_core.abtest``) on Claude transcripts.

At session start each testable saver (caveman, smart RTK) is switched on or off at random for the
session; caveman's rules load as extra context when it is on. Usage per prompt is read from the
session's transcript.
"""

from __future__ import annotations

import json
import os
import random  # noqa: F401 - tests fix the draw through ab.random

from tokenops_core import abtest
from tokenops_core.abtest import MIN_SESSIONS, NAMES, SAVERS, render

from . import caveman, rtk, settings
from .cost import breakdown
from .transcript import TranscriptState, update

__all__ = ["MIN_SESSIONS", "NAMES", "SAVERS", "render", "results", "session_start", "testable"]


def testable() -> dict[str, bool]:
    return {"caveman": caveman.status() == "testable", "rtk": rtk.status().startswith("on")}


def session_start(payload: dict) -> dict | None:
    """Pick this session's arms (kept on resume and compaction); load caveman when it is on."""
    if not settings.load_config().get("saver"):
        return None
    sid = payload.get("session_id") or "unknown"
    arms = abtest.pick(sid, testable(), payload.get("transcript_path") or "")
    if not arms.get("caveman"):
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


def usage_per_prompt(path: str) -> float | None:
    if not path or not os.path.exists(path):
        return None
    prompts = _prompts(path)
    if prompts == 0:
        return None
    state = TranscriptState()
    update(state, path)
    return breakdown(state.responses.values())["cost_usd"] / prompts


def results() -> dict[str, dict]:
    """Per saver: sessions on and off, measured change and verdict. Saves decisions to config."""
    return abtest.results(usage_per_prompt)
