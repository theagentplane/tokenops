"""Read Codex CLI session logs (``~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl``).

Each model response is a ``token_usage_record`` line (``response_id``, ``model``, ``usage``).
Older Codex versions only write ``event_msg`` / ``token_count`` with ``last_token_usage``; then
the model comes from the turn's ``turn_context`` and a repeated count (same running total) is
skipped. OpenAI counts cached tokens inside ``input_tokens`` and reasoning inside
``output_tokens``; ``usage`` maps them to the core's shape (uncached input, cache reads, writes).

Prompts are ``item_completed`` events of type ``UserMessage`` (or the older ``user_message``
event). Shell output comes from ``CommandExecution`` items.
"""

from __future__ import annotations

import glob
import itertools
import json
import os
import time

from tokenops_core import overhead
from tokenops_core.calls import Prompt
from tokenops_core.rtk import RTK_CMD
from tokenops_core.sessions import Typed, Used, epoch, project_name, prompts


def home() -> str:
    return os.environ.get("CODEX_HOME") or os.path.expanduser("~/.codex")


def usage(u: dict) -> dict:
    """OpenAI usage to the core's shape."""
    cached = u.get("cached_input_tokens") or 0
    written = u.get("cache_write_input_tokens") or 0
    return {
        "input_tokens": max(0, (u.get("input_tokens") or 0) - cached - written),
        "cache_read_input_tokens": cached,
        "cache_creation": {"ephemeral_5m_input_tokens": written, "ephemeral_1h_input_tokens": 0},
        "output_tokens": u.get("output_tokens") or 0,
    }


def _command(item: dict) -> str:
    parsed = item.get("parsed_cmd") or []
    if parsed and isinstance(parsed[0], dict) and parsed[0].get("cmd"):
        return str(parsed[0]["cmd"])
    cmd = item.get("command")
    return str(cmd[-1] if isinstance(cmd, list) and cmd else cmd or "")


def read(path: str) -> tuple[list, str | None, tuple[int, int]]:
    """(events, cwd, (tool output chars, chars from RTK-compactable commands))."""
    events: list = []
    cwd = None
    model = ""
    sub = False
    records = False
    last_total = None
    tool = rtk = 0
    pending: list[Used] = []
    with open(path, encoding="utf-8", errors="ignore") as f:
        for raw in f:
            try:
                o = json.loads(raw)
            except ValueError:
                continue
            p = o.get("payload") or {}
            kind, ptype = o.get("type"), p.get("type")
            ts = epoch(o.get("timestamp"))
            if kind == "session_meta":
                cwd = p.get("cwd") or cwd
                sub = bool(p.get("parent_thread_id"))  # a subagent's own rollout
            elif kind == "turn_context":
                model = p.get("model") or model
                cwd = cwd or p.get("cwd")
            elif kind == "token_usage_record":
                records = True
                rid = p.get("response_id") or f"{path}:{len(events)}"
                events.append(
                    Used(ts, rid, p.get("model") or model, usage(p.get("usage") or {}), sub)
                )
            elif kind == "event_msg" and ptype == "token_count":
                info = p.get("info") or {}
                total = (info.get("total_token_usage") or {}).get("total_tokens")
                last = info.get("last_token_usage")
                if last and total != last_total:
                    last_total = total
                    pending.append(Used(ts, f"{path}:tc{len(pending)}", model, usage(last), sub))
            elif kind == "event_msg" and ptype in ("item_completed", "user_message"):
                item = p.get("item") or {}
                if ptype == "user_message" or item.get("type") == "UserMessage":
                    text = p.get("message") or " ".join(
                        str(c.get("text", ""))
                        for c in item.get("content") or []
                        if isinstance(c, dict)
                    )
                    if text.strip():
                        events.append(Typed(ts, " ".join(text.split())))
                elif item.get("type") == "CommandExecution":
                    n = len(str(item.get("aggregated_output") or ""))
                    tool += n
                    rtk += n if RTK_CMD.match(_command(item)) else 0
    if not records:  # older Codex: no per-response records, use the token counts
        events = sorted(events + pending, key=lambda e: e.ts or 0)
    return events, cwd, (tool, rtk)


def on_plan(path: str) -> bool:
    """Whether a session used a ChatGPT plan: its rate limits then name the plan."""
    try:
        with open(path, encoding="utf-8", errors="ignore") as f:
            for raw in f:
                if '"plan_type"' not in raw:
                    continue
                try:
                    p = json.loads(raw).get("payload") or {}
                except (ValueError, AttributeError):
                    continue
                if isinstance(p, dict) and (p.get("rate_limits") or {}).get("plan_type"):
                    return True
    except OSError:
        pass
    return False


def _meta(path: str) -> tuple[str, str]:
    """(thread id, parent thread id) from a rollout's first line."""
    try:
        with open(path, encoding="utf-8", errors="ignore") as f:
            p = json.loads(f.readline()).get("payload") or {}
    except (OSError, ValueError, AttributeError):
        return "", ""
    return str(p.get("id") or ""), str(p.get("parent_thread_id") or "")


def _root(path: str) -> tuple[str, str]:
    """(thread id, rollout) of the session a subagent works for; a session is its own."""
    sid, parent = _meta(path)
    for _ in range(10):  # subagents can start subagents
        found = [p for p in files() if parent and p.endswith(f"{parent}.jsonl")]
        if not found:
            return parent or sid, path
        path = found[0]
        sid, parent = _meta(path)
    return sid, path


def root(path: str) -> str:
    return _root(path)[0] if path else ""


def family_events(path: str) -> list[list]:
    """The events of a session and of every subagent under it, one list per rollout. A subagent
    has a rollout of its own, which names its parent."""
    if not path or not os.path.exists(path):
        return []
    sid, main = _root(path)
    started = os.path.basename(main)  # rollout-<start time>-<id>.jsonl: names sort by start
    children: dict[str, list[tuple[str, str]]] = {}
    for p in files():
        if os.path.basename(p) >= started and p != main:
            child, parent = _meta(p)
            children.setdefault(parent, []).append((child, p))
    paths, todo = [main], [sid]
    while todo:
        for child, p in children.pop(todo.pop(), []):
            paths.append(p)
            todo.append(child)
    return [read(p)[0] for p in paths]


def latest_session() -> tuple[str, float] | None:
    """(id, start time) of the newest top-level Codex session, or None. Subagents are skipped."""
    files = glob.glob(os.path.join(home(), "sessions", "*", "*", "*", "rollout-*.jsonl"))
    for path in sorted(files, key=os.path.getmtime, reverse=True)[:20]:
        try:
            with open(path, encoding="utf-8", errors="ignore") as f:
                o = json.loads(f.readline())
        except (OSError, ValueError):
            continue
        p = o.get("payload") or {}
        if o.get("type") != "session_meta" or p.get("parent_thread_id") or not p.get("id"):
            continue
        return str(p["id"]), epoch(p.get("timestamp") or o.get("timestamp")) or 0.0
    return None


def files() -> list[str]:
    """Every rollout, archived ones included."""
    out = glob.glob(os.path.join(home(), "sessions", "*", "*", "*", "rollout-*.jsonl"))
    return out + glob.glob(os.path.join(home(), "archived_sessions", "rollout-*.jsonl"))


def _folder(path: str) -> str:
    """Where a session ran, from the first records of its log, or ''."""
    try:
        with open(path, encoding="utf-8", errors="ignore") as f:
            for raw in itertools.islice(f, 5):
                o = json.loads(raw)
                cwd = (o.get("payload") or {}).get("cwd")
                if cwd:
                    return str(cwd)
    except (OSError, ValueError, AttributeError):
        pass
    return ""


def mcp_logs(since: float, project: str) -> list[str]:
    """Session logs written since ``since`` that ran in ``project`` ('' for all), for the ``mcp``
    saver."""
    return overhead.in_project(overhead.written_since(files(), since), project, _folder)


def find(days: int = 7, top: int = 3) -> tuple[list[Prompt], list[Prompt], int, int]:
    """(top prompts, all prompts, tool chars, RTK chars) for the last ``days`` days."""
    from tokenops_core.calls import rank

    cutoff = time.time() - days * 86400
    paths = files()
    seen: set[str] = set()
    out: list[Prompt] = []
    tool = rtk = 0
    for path in sorted((p for p in paths if os.path.getmtime(p) >= cutoff), key=os.path.getmtime):
        events, cwd, (t, r) = read(path)
        tool += t
        rtk += r
        out += prompts(events, path, project_name(cwd, "codex"), seen)
    worst, all_prompts = rank(out, cutoff, top)
    return worst, all_prompts, tool, rtk
