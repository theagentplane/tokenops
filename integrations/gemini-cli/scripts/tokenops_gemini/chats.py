"""Read Gemini CLI chat logs (``~/.gemini/tmp/<project>/chats/session-*.jsonl``).

The first line describes the session (``sessionId``, ``kind``: ``main`` or a subagent). Then each
message is a line: ``type: "user"`` (typed text, or ``functionResponse`` tool results) and
``type: "gemini"`` with ``tokens`` {input, output, cached, thoughts, tool, total} and ``model``.
One response is written again on later lines with the same ``id`` as its tool calls are added;
the last line wins. ``$set`` lines only update metadata. Gemini counts cached tokens inside
``input`` and bills ``thoughts`` as output. Older versions wrote one ``session-*.json`` with a
``messages`` list; both are read.
"""

from __future__ import annotations

import glob
import json
import os
import time

from tokenops_core import overhead
from tokenops_core.calls import Prompt, rank
from tokenops_core.rtk import RTK_CMD
from tokenops_core.sessions import Typed, Used, epoch, prompts

SHELL = "run_shell_command"


def home() -> str:
    return os.path.join(os.environ.get("GEMINI_CLI_HOME") or os.path.expanduser("~"), ".gemini")


def usage(t: dict) -> dict:
    cached = t.get("cached") or 0
    return {
        "input_tokens": max(0, (t.get("input") or 0) - cached),
        "cache_read_input_tokens": cached,
        "output_tokens": (t.get("output") or 0) + (t.get("thoughts") or 0),
    }


def _messages(path: str) -> tuple[list[dict], dict]:
    if path.endswith(".json"):
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            return [], {}
        return list(data.get("messages") or []), data
    rows: list[dict] = []
    meta: dict = {}
    with open(path, encoding="utf-8", errors="ignore") as f:
        for raw in f:
            try:
                o = json.loads(raw)
            except ValueError:
                continue
            if "$set" in o:
                continue
            if "sessionId" in o and "type" not in o:
                meta = o
                continue
            rows.append(o)
    return rows, meta


def _text(content) -> str | None:
    """The typed text of a user row, or None for tool results and the CLI's own context."""
    if isinstance(content, str):
        text = content
    elif isinstance(content, list):
        if any(isinstance(c, dict) and "functionResponse" in c for c in content):
            return None
        text = " ".join(str(c.get("text", "")) for c in content if isinstance(c, dict))
    else:
        return None
    text = " ".join(text.split())
    return None if not text or text.startswith("<") else text


def read(path: str) -> tuple[list, tuple[int, int]]:
    """(events in log order, (tool output chars, chars from RTK-compactable commands))."""
    rows, meta = _messages(path)
    sub = (meta.get("kind") or "main") != "main"
    by_id: dict[str, dict] = {}
    order: list[tuple[str, object]] = []
    shell: dict[str, str] = {}
    tool = rtk = 0
    for o in rows:
        kind = o.get("type")
        if kind == "gemini" and o.get("tokens"):
            mid = o.get("id") or f"{path}:{len(order)}"
            if mid not in by_id:
                order.append(("call", mid))
            by_id[mid] = o
            for call in o.get("toolCalls") or []:
                if call.get("name") == SHELL:
                    shell[call.get("id", "")] = str((call.get("args") or {}).get("command", ""))
        elif kind == "user":
            content = o.get("content")
            for c in content if isinstance(content, list) else []:
                r = c.get("functionResponse") if isinstance(c, dict) else None
                if r:
                    n = len(json.dumps(r.get("response") or {}))
                    tool += n
                    rtk += n if RTK_CMD.match(shell.get(r.get("id", ""), "")) else 0
            text = None if sub else _text(content)
            if text:
                order.append(("typed", Typed(epoch(o.get("timestamp")), text)))
    events: list = []
    for kind, x in order:
        if kind == "typed":
            events.append(x)
            continue
        o = by_id[x]  # type: ignore[index]
        at = epoch(o.get("timestamp"))
        events.append(Used(at, x, o.get("model") or "", usage(o["tokens"]), sub))  # type: ignore[arg-type]
    return events, (tool, rtk)


def files() -> list[str]:
    base = os.path.join(home(), "tmp", "*", "chats")
    return glob.glob(os.path.join(base, "session-*.jsonl")) + glob.glob(
        os.path.join(base, "session-*.json")
    )


def subagents(path: str, session_id: str) -> list[str]:
    """The logs of a session's subagents: ``chats/<session id>/<agent id>.jsonl``."""
    if not path or not session_id:
        return []
    return glob.glob(os.path.join(glob.escape(os.path.dirname(path)), session_id, "*.jsonl"))


def _folder(path: str) -> str:
    """Where a session ran: Gemini CLI names it in ``.project_root`` beside its chats, or ''."""
    root = os.path.join(os.path.dirname(os.path.dirname(path)), ".project_root")
    try:
        with open(root, encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def mcp_logs(since: float, project: str) -> list[str]:
    """Session logs written since ``since`` that ran in ``project`` ('' for all), for the ``mcp``
    saver."""
    return overhead.in_project(overhead.written_since(files(), since), project, _folder)


def find(days: int = 7, top: int = 3) -> tuple[list[Prompt], list[Prompt], int, int]:
    cutoff = time.time() - days * 86400
    seen: set[str] = set()
    out: list[Prompt] = []
    tool = rtk = 0
    for path in sorted((p for p in files() if os.path.getmtime(p) >= cutoff), key=os.path.getmtime):
        events, (t, r) = read(path)
        tool += t
        rtk += r
        project = os.path.basename(os.path.dirname(os.path.dirname(path)))
        out += prompts(events, path, project, seen)
    worst, all_prompts = rank(out, cutoff, top)
    return worst, all_prompts, tool, rtk
