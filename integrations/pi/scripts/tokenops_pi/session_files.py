"""Read Pi session files (``~/.pi/agent/sessions/--<path>--/<timestamp>_<id>.jsonl``).

The first line is the session's header (``cwd``). ``message`` entries hold a ``user`` prompt, an
``assistant`` reply with ``model`` and ``usage`` {input, output, cacheRead, cacheWrite}, or a
``toolResult``; a ``bashExecution`` is a command the user ran with ``!``. ``input`` leaves cached
tokens out and ``output`` includes reasoning. ``usage``, ``compaction`` and ``branch_summary``
entries carry the usage of calls Pi made itself. A file is a tree: abandoned branches were paid
for too, so every entry counts. A forked session copies its parent's entries, timestamps included.
"""

from __future__ import annotations

import glob
import json
import os
import time

from tokenops_core.calls import Prompt, rank
from tokenops_core.rtk import RTK_CMD
from tokenops_core.sessions import Typed, Used, epoch, project_name, prompts


def home() -> str:
    return os.environ.get("PI_CODING_AGENT_DIR") or os.path.join(
        os.path.expanduser("~"), ".pi", "agent"
    )


def model_id(model: str) -> str:
    """Pi's model id as the price book spells it: no ``provider/`` prefix, dashes for Claude."""
    m = (model or "").rsplit("/", 1)[-1]
    return m.replace(".", "-") if m.startswith("claude-") else m


def usage(u: dict) -> dict:
    write, hour = u.get("cacheWrite") or 0, u.get("cacheWrite1h") or 0
    return {
        "input_tokens": u.get("input") or 0,
        "output_tokens": u.get("output") or 0,
        "cache_read_input_tokens": u.get("cacheRead") or 0,
        "cache_creation_input_tokens": write,
        "cache_creation": {
            "ephemeral_5m_input_tokens": max(0, write - hour),
            "ephemeral_1h_input_tokens": hour,
        },
    }


def _text(content) -> str:
    if isinstance(content, str):
        return content
    blocks = content if isinstance(content, list) else []
    return "\n".join(str(b.get("text") or "") for b in blocks if isinstance(b, dict))


def read(path: str) -> tuple[list, tuple[int, int], str]:
    """(events in log order, (tool output chars, chars from RTK-able commands), cwd)."""
    events: list = []
    shell: dict[str, str] = {}
    tool = rtk = 0
    cwd = ""
    try:
        f = open(path, encoding="utf-8", errors="ignore")
    except OSError:
        return [], (0, 0), ""
    with f:
        for raw in f:
            try:
                o = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(o, dict):
                continue
            if o.get("type") == "session":
                cwd = o.get("cwd") or ""
                continue
            m = o.get("message") if o.get("type") == "message" else o
            if not isinstance(m, dict):
                continue
            at, role = epoch(o.get("timestamp")), m.get("role")
            if role == "user":
                text = " ".join(_text(m.get("content")).split())
                if text:
                    events.append(Typed(at, text))
                continue
            for b in m.get("content") if isinstance(m.get("content"), list) else []:
                if isinstance(b, dict) and b.get("type") == "toolCall" and b.get("name") == "bash":
                    shell[b.get("id") or ""] = str((b.get("arguments") or {}).get("command"))
            if role in ("toolResult", "bashExecution"):
                mine = role == "bashExecution"
                if mine and m.get("excludeFromContext"):
                    continue
                n = len(str(m.get("output") or "") if mine else _text(m.get("content")))
                command = str(m.get("command")) if mine else shell.get(m.get("toolCallId"), "")
                tool += n
                rtk += n if RTK_CMD.match(command) else 0
            u = m.get("usage")
            if isinstance(u, dict) and any(
                u.get(k) for k in ("input", "output", "cacheRead", "cacheWrite")
            ):
                uid = f"{o.get('id')}:{o.get('timestamp')}"
                events.append(Used(at, uid, model_id(m.get("model") or ""), usage(u)))
    return events, (tool, rtk), cwd


def files() -> list[str]:
    root = os.environ.get("PI_CODING_AGENT_SESSION_DIR") or os.path.join(home(), "sessions")
    return glob.glob(os.path.join(root, "**", "*.jsonl"), recursive=True)


def find(days: int = 7, top: int = 3) -> tuple[list[Prompt], list[Prompt], int, int]:
    cutoff = time.time() - days * 86400
    seen: set[str] = set()
    out: list[Prompt] = []
    tool = rtk = 0
    for path in sorted((p for p in files() if os.path.getmtime(p) >= cutoff), key=os.path.getmtime):
        events, (t, r), cwd = read(path)
        tool += t
        rtk += r
        out += prompts(events, path, project_name(cwd), seen)
    worst, all_prompts = rank(out, cutoff, top)
    return worst, all_prompts, tool, rtk
