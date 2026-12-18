"""Resume guard for Claude Code: find the last response, then the core decides.

After a break longer than the cache lifetime (1 hour on Claude plans, 5 minutes on an API key by
default), the next message writes the whole conversation to the cache again, at 2x (1 hour) or
1.25x (5 minutes) the input price. The guard holds that message once, says what it will cost and
offers cheaper ways on. Sending it again goes through, so it never traps anyone.
"""

from __future__ import annotations

import datetime as dt
import json
import os

from tokenops_core import governor
from tokenops_core.governor import Can, Event

TAIL_BYTES = 4_000_000


def last_response(transcript_path: str) -> dict | None:
    """The newest main-thread response: timestamp, model, context size, cache lifetime."""
    try:
        with open(transcript_path, "rb") as f:
            f.seek(max(0, os.path.getsize(transcript_path) - TAIL_BYTES))
            lines = f.read().splitlines()
    except OSError:
        return None
    for raw in reversed(lines):
        try:
            o = json.loads(raw)
        except ValueError:
            continue
        msg = o.get("message") or {}
        usage = msg.get("usage")
        if o.get("type") != "assistant" or o.get("isSidechain") or not usage:
            continue
        if msg.get("model") == "<synthetic>":
            continue
        cc = usage.get("cache_creation") or {}
        context = sum(
            usage.get(k) or 0
            for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
        )
        try:
            ts = dt.datetime.fromisoformat(o["timestamp"].replace("Z", "+00:00")).timestamp()
        except (KeyError, ValueError):
            return None
        # The cache this session writes to: 5 minutes only when the last write was a 5m write.
        five_min = (cc.get("ephemeral_5m_input_tokens") or 0) > 0 and not cc.get(
            "ephemeral_1h_input_tokens"
        )
        ttl = 300 if five_min else 3600
        return {"ts": ts, "model": msg.get("model", ""), "context": context, "ttl": ttl}
    return None


#: What Claude Code's hooks can do for the governor (``tokenops_core.governor``). PostToolUse
#: can add context and stop the turn, but replace the output of MCP tools only, so the output
#: cap adds a note instead of trimming.
CAN = frozenset({Can.BLOCK, Can.CONTEXT, Can.COMMAND, Can.STOP})


def calls(transcript_path: str) -> list:
    """This session's model calls, subagents included, for the spend cap."""
    if not transcript_path or not os.path.exists(transcript_path):
        return []
    from .prompts import _session
    from .transcript import transcript_files

    files = transcript_files(transcript_path)
    prompts = _session(files[0], files[1:], set()) if files else []
    return [c for p in prompts for c in p.calls]


def event(kind: str, payload: dict, **fields) -> Event:
    path = payload.get("transcript_path") or ""
    return Event(
        kind,
        payload.get("session_id") or "unknown",
        last=lambda: last_response(path),
        calls=lambda: calls(path),
        **fields,
    )


def check(payload: dict, now: float | None = None) -> dict | None:
    """UserPromptSubmit handler. Returns a block decision, or None to let the prompt through."""
    d = governor.handle(
        event(governor.PROMPT, payload, prompt=payload.get("prompt") or "", now=now), CAN
    )
    return {"decision": "block", "reason": d.block} if d.block else None
