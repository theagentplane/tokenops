"""Turn one session's log, read as a list of events, into prompts and their calls.

A surface reader yields, in log order, ``Typed(ts, text)`` for each prompt the user typed and
``Used(ts, id, model, usage)`` for each model response. ``prompts`` groups the calls under the
prompt before them and prices them; ``seen`` holds response ids already counted, so a forked
session that copies its parent's history counts each call once.
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass

from . import lifetime
from .calls import Prompt, new_call


@dataclass
class Typed:
    ts: float | None
    text: str


@dataclass
class Used:
    ts: float | None
    id: str
    model: str
    usage: dict
    sub: bool = False
    ttl: int | None = None  # the cache lifetime the log gives for this call, in seconds


def epoch(ts: str | None) -> float | None:
    """ISO 8601 (``Z`` and any number of fraction digits allowed) to epoch seconds."""
    if not ts:
        return None
    # Python 3.10 only reads fractions of exactly 3 or 6 digits.
    ts = re.sub(r"\.(\d+)", lambda m: "." + m[1][:6].ljust(6, "0"), ts.replace("Z", "+00:00"))
    try:
        return dt.datetime.fromisoformat(ts).timestamp()
    except ValueError:
        return None


def project_name(cwd: str | None, fallback: str = "") -> str:
    """The folder's name, from a Windows or a POSIX path, whichever OS reads it."""
    return (re.split(r"[\\/]", cwd.rstrip("\\/"))[-1] or cwd) if cwd else fallback


def prompts(events: list, session: str, project: str, seen: set[str]) -> list[Prompt]:
    out: list[Prompt] = []
    current: Prompt | None = None
    prev = None
    for e in events:
        if isinstance(e, Typed):
            current = Prompt(e.ts, e.text, project, session)
            out.append(current)
            continue
        if e.ts is None:
            continue
        gap = e.ts - prev if prev else None
        prev = e.ts
        if e.id in seen:  # copied history from a parent session: timing only
            continue
        seen.add(e.id)
        if current is None:
            current = Prompt(e.ts, "", project, session)
            out.append(current)
        current.calls.append(new_call(e.ts, e.model, e.usage, gap, e.sub, ttl=e.ttl))
    for p in out:
        p.ts = p.ts or (p.calls[0].ts if p.calls else None)
    return [p for p in out if p.calls]


def last_response(events: list) -> dict | None:
    """The newest main-thread response, for the resume guard."""
    for e in reversed(events):
        if isinstance(e, Used) and not e.sub and e.ts is not None:
            u = e.usage
            w = (u.get("cache_creation") or {}).values()
            context = sum(u.get(k) or 0 for k in ("input_tokens", "cache_read_input_tokens"))
            return {
                "ts": e.ts,
                "model": e.model,
                "context": context + sum(x or 0 for x in w),
                "ttl": lifetime.ttl_for(e.model, e.ttl),
            }
    return None
