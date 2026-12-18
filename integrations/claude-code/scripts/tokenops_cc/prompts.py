"""Your Claude Code prompts, each with every model call it led to, read once for the report.

Claude Code writes one line per content block, so one response repeats its ``message.id``; the
last line carries the final usage. Subagent transcripts sit next to the main one. Forked sessions
copy their parent's history into a new file, so each call is counted once across all files. The
pricing, causes and report lines are the shared core's (``tokenops_core.calls``).
"""

from __future__ import annotations

import bisect
import datetime as dt
import glob
import json
import os
import re
import time

from tokenops_core.calls import Call, Prompt, new_call, prompt_lines, rank

_NOISE = ("<", "Caveat:", "This session is being continued", "[Request interrupted")
_TAG = re.compile(r"<([a-z][\w-]*)\b[^>]*>.*?</\1>", re.S)
#: Blocks the app adds to a message, not a turn of their own.
_ADDED = {
    "system-reminder",
    "local-command-stdout",
    "local-command-stderr",
    "local-command-caveat",
    "command-message",
    "command-args",
    "user-prompt-submit-hook",
}


def _epoch(ts: str | None) -> float | None:
    try:
        return dt.datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp() if ts else None
    except ValueError:
        return None


def _typed_text(o: dict) -> str | None:
    """The text a person typed, or None for tool results, meta and system lines."""
    if o.get("type") != "user" or o.get("isMeta") or o.get("isCompactSummary"):
        return None
    if o.get("isSidechain"):
        return None
    c = (o.get("message") or {}).get("content")
    if isinstance(c, list):
        if any(isinstance(b, dict) and b.get("type") == "tool_result" for b in c):
            return None
        c = " ".join(b.get("text", "") for b in c if isinstance(b, dict))
    raw = str(c or "")
    if "<task-notification>" in raw:
        return "(a background task finished)"
    cmd = re.search(r"<command-name>\s*(/[\w:-]+)", raw)
    text = " ".join(_TAG.sub(" ", raw).split())  # drop reminders and other blocks the app adds
    if not text and cmd:
        return cmd.group(1)
    if not text and "<pasted_content" in raw:
        return "(pasted text)"
    if not text:  # a turn another program started (a wake, a relay, a scheduled run)
        tags = [m.group(1) for m in _TAG.finditer(raw)]
        first = next((t for t in tags if t not in _ADDED), None)
        if first:
            return f"(automated: {first})"
    return None if not text or text.startswith(_NOISE) else text


def _project(cwd: str | None, path: str) -> str:
    if cwd:
        return os.path.basename(cwd.rstrip("\\/")) or cwd
    folder = os.path.basename(os.path.dirname(path))  # e.g. C--Users-me-src-myapp
    return folder.rsplit("-", 1)[-1] or folder


def _calls(path: str, seen: set[str], sub: bool) -> tuple[list, str | None]:
    """[(prompt index, prompt line, Call)] for calls not counted yet, and the session's cwd."""
    found: dict[str, list] = {}
    order: list[str] = []
    prompts: list[tuple[float | None, str]] = []
    cwd = None
    with open(path, encoding="utf-8", errors="ignore") as f:
        for raw in f:
            try:
                o = json.loads(raw)
            except ValueError:
                continue
            cwd = cwd or o.get("cwd")
            typed = None if sub else _typed_text(o)
            if typed is not None:
                prompts.append((_epoch(o.get("timestamp")), typed))
                continue
            m = o.get("message") or {}
            mid, usage = m.get("id"), m.get("usage")
            if o.get("type") != "assistant" or not mid or not usage:
                continue
            if m.get("model") == "<synthetic>":
                continue
            if mid not in found:
                order.append(mid)
                found[mid] = [o.get("timestamp"), m.get("model") or "", usage, len(prompts) - 1]
            found[mid][2] = usage  # the last line of a response carries its final usage
    out, prev = [], None
    for mid in order:
        ts_raw, model, usage, i = found[mid]
        t = _epoch(ts_raw)
        if t is None:
            continue
        gap = t - prev if prev else None
        prev = t
        if mid in seen:  # copied history from a parent session: timing only
            continue
        seen.add(mid)
        call = new_call(t, model, usage, gap, sub)
        out.append((i, prompts[i] if i >= 0 else (None, ""), call))
    return out, cwd


def _session(main: str, subs: list[str], seen: set[str]) -> list[Prompt]:
    calls, cwd = _calls(main, seen, sub=False)
    project = _project(cwd, main)
    by_index: dict[int, Prompt] = {}
    for i, (ts, text), call in calls:
        p = by_index.setdefault(i, Prompt(ts, text, project, main))
        p.calls.append(call)
    prompts = sorted(by_index.values(), key=lambda p: p.ts or p.calls[0].ts)
    for p in prompts:
        p.ts = p.ts or p.calls[0].ts
    starts = [p.ts for p in prompts]
    for path in subs:
        for _, _, call in _calls(path, seen, sub=True)[0]:
            k = bisect.bisect_right(starts, call.ts) - 1
            if k < 0:  # a subagent with no prompt before it in this session
                prompts.insert(0, Prompt(call.ts, "", project, main))
                starts.insert(0, call.ts)
                k = 0
            prompts[k].calls.append(call)
    return prompts


def find(projects_dir: str, days: int = 7, top: int = 3) -> tuple[list[Prompt], list[Prompt]]:
    """(top prompts by cost, all prompts with calls) for the last ``days`` days."""
    cutoff = time.time() - days * 86400
    seen: set[str] = set()
    sessions = []
    leftover = set(glob.glob(os.path.join(projects_dir, "*", "*", "subagents", "*.jsonl")))
    for main in glob.glob(os.path.join(projects_dir, "*", "*.jsonl")):
        subs = sorted(glob.glob(os.path.join(main[:-6], "subagents", "*.jsonl")))
        leftover -= set(subs)
        newest = max([os.path.getmtime(main)] + [os.path.getmtime(s) for s in subs])
        if newest >= cutoff:
            sessions.append((os.path.getmtime(main), main, subs))
    prompts: list[Prompt] = []
    for _, main, subs in sorted(sessions):  # parents before their forks
        prompts += _session(main, subs, seen)
    for path in sorted(leftover, key=os.path.getmtime):  # subagents whose session is gone
        if os.path.getmtime(path) >= cutoff:
            calls, cwd = _calls(path, seen, sub=True)
            if calls:
                p = Prompt(calls[0][2].ts, "", _project(cwd, os.path.dirname(path)), path)
                p.calls = [c for _, _, c in calls]
                prompts.append(p)
    return rank(prompts, cutoff, top)


__all__ = ["Call", "Prompt", "find", "prompt_lines"]
