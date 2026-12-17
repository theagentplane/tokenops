"""Read Antigravity CLI transcripts (``~/.gemini/antigravity-cli/brain/<id>/.system_generated/
logs/transcript_full.jsonl``).

One line per step. ``USER_INPUT`` steps hold the typed text inside ``<USER_REQUEST>``.
``PLANNER_RESPONSE`` steps are model calls, with ``model``, ``input_tokens`` (not counting cached
input), ``cache_read_tokens``, ``output_tokens`` and ``tool_calls``; the tool results follow as
``GENERIC`` steps, in call order. Numbers are written as strings. ``history.jsonl`` maps a
conversation to its workspace folder.
"""

from __future__ import annotations

import glob
import json
import os
import re
import time

from tokenops_core.calls import Prompt, rank
from tokenops_core.rtk import RTK_CMD
from tokenops_core.sessions import Typed, Used, epoch, prompts

SHELL = "run_command"
REQUEST = re.compile(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", re.S)


def home() -> str:
    base = os.environ.get("GEMINI_CLI_HOME") or os.path.expanduser("~")
    return os.path.join(base, ".gemini", "antigravity-cli")


def _int(x) -> int:
    try:
        return int(x or 0)
    except (TypeError, ValueError):
        return 0


def usage(step: dict) -> dict:
    return {
        "input_tokens": _int(step.get("input_tokens")),
        "cache_read_input_tokens": _int(step.get("cache_read_tokens")),
        "output_tokens": _int(step.get("output_tokens")),
    }


def _typed(content: str) -> str | None:
    m = REQUEST.search(content or "")
    text = " ".join((m.group(1) if m else "").split())
    return text or None


def read(path: str) -> tuple[list, tuple[int, int]]:
    """(events in step order, (tool output chars, chars from RTK-compactable commands))."""
    events: list = []
    pending: list[str] = []  # commands of the calls whose results come next, in order
    tool = rtk = 0
    with open(path, encoding="utf-8", errors="ignore") as f:
        for raw in f:
            try:
                s = json.loads(raw)
            except ValueError:
                continue
            kind, at = s.get("type"), epoch(s.get("created_at"))
            if kind == "USER_INPUT":
                text = _typed(s.get("content") or "")
                if text:
                    events.append(Typed(at, text))
            elif kind == "PLANNER_RESPONSE" and "input_tokens" in s:
                mid = f"{path}:{s.get('step_index')}"
                events.append(Used(at, mid, s.get("model") or "", usage(s), False))
                pending = [
                    str((c.get("args") or {}).get("CommandLine", ""))
                    if c.get("name") == SHELL
                    else ""
                    for c in s.get("tool_calls") or []
                    if isinstance(c, dict)
                ]
            elif kind == "GENERIC" and pending:
                n = len(s.get("content") or "")
                tool += n
                rtk += n if RTK_CMD.match(pending.pop(0)) else 0
    return events, (tool, rtk)


def files() -> list[str]:
    pattern = os.path.join(
        home(), "brain", "*", ".system_generated", "logs", "transcript_full.jsonl"
    )
    return glob.glob(pattern)


def workspaces() -> dict[str, str]:
    """Conversation id -> workspace folder name, from the CLI's prompt history."""
    out: dict[str, str] = {}
    try:
        with open(os.path.join(home(), "history.jsonl"), encoding="utf-8", errors="ignore") as f:
            for raw in f:
                try:
                    h = json.loads(raw)
                except ValueError:
                    continue
                if h.get("conversationId") and h.get("workspace"):
                    out[h["conversationId"]] = re.split(r"[\\/]", h["workspace"].rstrip("\\/"))[-1]
    except OSError:
        pass
    return out


def conversation(path: str) -> str:
    return os.path.basename(os.path.dirname(os.path.dirname(os.path.dirname(path))))


def find(days: int = 7, top: int = 3) -> tuple[list[Prompt], list[Prompt], int, int]:
    cutoff = time.time() - days * 86400
    names = workspaces()
    seen: set[str] = set()
    out: list[Prompt] = []
    tool = rtk = 0
    for path in sorted((p for p in files() if os.path.getmtime(p) >= cutoff), key=os.path.getmtime):
        events, (t, r) = read(path)
        tool += t
        rtk += r
        out += prompts(events, path, names.get(conversation(path), "agy"), seen)
    worst, all_prompts = rank(out, cutoff, top)
    return worst, all_prompts, tool, rtk
