"""Read Antigravity transcripts (``~/.gemini/<surface>/brain/<id>/.system_generated/logs/
transcript_full.jsonl``). The CLI (``agy``) writes under ``antigravity-cli``; the desktop App and the
Antigravity IDE both write under ``antigravity`` (``antigravity-ide`` holds only a migration marker
as of IDE 2.10, and is read in case a later build moves there). All use the same format.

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

from tokenops_core import overhead
from tokenops_core.calls import Prompt, rank
from tokenops_core.rtk import RTK_CMD
from tokenops_core.sessions import Typed, Used, epoch, prompts

SHELL = "run_command"
REQUEST = re.compile(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", re.S)


SURFACES = ("antigravity-cli", "antigravity", "antigravity-ide")


def gemini() -> str:
    base = os.environ.get("GEMINI_CLI_HOME") or os.path.expanduser("~")
    return os.path.join(base, ".gemini")


def home() -> str:
    """The CLI's data folder."""
    return os.path.join(gemini(), SURFACES[0])


def homes() -> list[str]:
    """Data folders of every Antigravity surface: CLI, then App and IDE."""
    return [os.path.join(gemini(), s) for s in SURFACES]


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


def typed(content: str) -> str | None:
    """The typed text of a message, if it is wrapped in ``<USER_REQUEST>``."""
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
                text = typed(s.get("content") or "")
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
    out: list[str] = []
    for h in homes():
        out += glob.glob(
            os.path.join(h, "brain", "*", ".system_generated", "logs", "transcript_full.jsonl")
        )
    return out


def workspaces() -> dict[str, str]:
    """Conversation id -> workspace folder name, from each surface's prompt history."""
    out: dict[str, str] = {}
    for h in homes():
        try:
            with open(os.path.join(h, "history.jsonl"), encoding="utf-8", errors="ignore") as f:
                for raw in f:
                    try:
                        e = json.loads(raw)
                    except ValueError:
                        continue
                    if e.get("conversationId") and e.get("workspace"):
                        out[e["conversationId"]] = re.split(r"[\\/]", e["workspace"].rstrip("\\/"))[
                            -1
                        ]
        except OSError:
            pass
    out.update({k: v for k, v in _summaries().items() if k not in out})
    return out


def _summaries() -> dict[str, str]:
    """Conversation id -> workspace folder name, from the App/IDE's ``conversation_summaries.db``
    (``workspace_uris`` is a JSON list of ``file:///c%3A/...`` URLs). Read-only; empty on any error."""
    import sqlite3
    from urllib.parse import unquote, urlsplit

    out: dict[str, str] = {}
    for h in homes()[1:]:
        db = os.path.join(h, "conversation_summaries.db")
        if not os.path.exists(db):
            continue
        try:
            uri = "file:" + db.replace("\\", "/") + "?mode=ro"
            con = sqlite3.connect(uri, uri=True, timeout=1)
            try:
                rows = con.execute(
                    "SELECT conversation_id, workspace_uris FROM conversation_summaries"
                ).fetchall()
            finally:
                con.close()
        except sqlite3.Error:
            continue
        for cid, uris in rows:
            try:
                first = (json.loads(uris or "[]") or [""])[0]
            except (ValueError, TypeError):
                continue
            path = unquote(urlsplit(first).path).rstrip("/")
            if cid and path:
                out[cid] = path.split("/")[-1]
    return out


def surface(path: str) -> str:
    """Short label for the surface that wrote a transcript: ``agy`` or ``app/ide``."""
    return (
        "agy"
        if os.sep + SURFACES[0] + os.sep in path or "/" + SURFACES[0] + "/" in path
        else "app/ide"
    )


def conversation(path: str) -> str:
    return os.path.basename(os.path.dirname(os.path.dirname(os.path.dirname(path))))


def mcp_logs(since: float, project: str) -> list[str]:
    """Session logs written since ``since``, for the ``mcp`` saver. Every project's: the agent's own
    switch covers them all."""
    return overhead.written_since(files(), since)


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
        out += prompts(events, path, names.get(conversation(path)) or surface(path), seen)
    worst, all_prompts = rank(out, cutoff, top)
    return worst, all_prompts, tool, rtk
