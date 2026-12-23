"""Keep-warm: while the user is away, re-read the session's prompt cache before it expires.

The ``keepwarm`` saver: off by default, on with ``saver set keepwarm on`` in saver mode. While it is
off, a session start mentions it now and then (``nudge``). No proxy and no
credentials: a ``Stop`` hook with ``asyncRewake`` waits in the background and, shortly before the
1-hour cache expires, exits 2 so Claude Code itself sends one tiny turn (ADR 0029).

It sends as many pings as would have paid off over the user's own past breaks, never pings a cache
that has already expired, and stops for the session when a ping turns out to have rewritten it.
"""

from __future__ import annotations

import glob
import json
import os
import re
import sys
import time
import uuid
from pathlib import Path

from tokenops_core import modes, prices, settings
from tokenops_core.sessions import epoch

MARK = "TokenOps keep-warm ping"
MESSAGE = (
    f"{MARK} (automatic, not from the user). Reply with exactly: ok. "
    "Do not use tools and do not continue any task."
)
TTL = 3600
WAIT = 50 * 60  # from the last response; the lifetime counts from the request's start
MARGIN = 60  # closer to expiry than this, a ping could arrive too late and pay a rewrite
MIN_CONTEXT = 40_000
MAX_PINGS = 9  # per break, about 8 hours
MAX_TOTAL = 30  # per session, whatever else happens
DEFAULT_PINGS = 3  # until there is enough history to judge
MIN_BREAKS = 10
STEP = 15
TAIL_BYTES = 4_000_000
NUDGE_EVERY = 14 * 86400


def _path(session_id: str) -> Path:
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", session_id or "unknown")[:128]
    return settings.data_dir() / "keepwarm" / f"{safe}.json"


def load(session_id: str) -> dict:
    try:
        return json.loads(_path(session_id).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save(session_id: str, state: dict) -> None:
    path = _path(session_id)
    path.parent.mkdir(exist_ok=True)
    tmp = path.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(state), encoding="utf-8")
    os.replace(tmp, path)


def last_call(transcript: str) -> dict | None:
    """The newest main-thread response: when, model, context size and what it did to the cache."""
    try:
        with open(transcript, "rb") as f:
            f.seek(max(0, os.path.getsize(transcript) - TAIL_BYTES))
            lines = f.read().splitlines()
    except OSError:
        return None
    typed = None
    for raw in reversed(lines):
        try:
            if _typed(json.loads(raw)):
                typed = json.loads(raw).get("timestamp")
                break
        except (ValueError, AttributeError):
            continue
    for raw in reversed(lines):
        try:
            o = json.loads(raw)
            msg = o.get("message") or {}
            usage = msg.get("usage")
            if o.get("type") != "assistant" or o.get("isSidechain") or not usage:
                continue
        except (ValueError, AttributeError):
            continue
        ts = epoch(o.get("timestamp"))
        if msg.get("model") == "<synthetic>" or ts is None:
            continue
        write = usage.get("cache_creation_input_tokens") or 0
        read = usage.get("cache_read_input_tokens") or 0
        cc = usage.get("cache_creation") or {}
        return {
            "ts": ts,
            "typed": typed,
            "model": msg.get("model", ""),
            "read": read,
            "write": write,
            "context": read + write + (usage.get("input_tokens") or 0),
            "five_minute": bool(cc.get("ephemeral_5m_input_tokens"))
            and not cc.get("ephemeral_1h_input_tokens"),
        }
    return None


def _typed(o: dict) -> bool:
    """A prompt the user typed, not a tool result, a meta line or our own ping."""
    if o.get("type") != "user" or o.get("isMeta") or o.get("isSidechain"):
        return False
    content = (o.get("message") or {}).get("content")
    if isinstance(content, list):
        if any(b.get("type") == "tool_result" for b in content if isinstance(b, dict)):
            return False
        content = " ".join(str(b.get("text", "")) for b in content if isinstance(b, dict))
    return bool(content) and MARK not in str(content)


def breaks(projects: str, now: float, days: int = 30) -> list[float]:
    """Seconds from a response to the next typed prompt, for every break over ``WAIT``.

    A session left for more than a day and never resumed counts as an endless break; leaving those
    out would make pinging look far better than it is.
    """
    out: list[float] = []
    for path in glob.glob(os.path.join(projects, "*", "*.jsonl")):
        try:
            if os.path.getmtime(path) < now - days * 86400:
                continue
            with open(path, encoding="utf-8", errors="replace") as f:
                last = None
                for line in f:
                    try:
                        o = json.loads(line)
                        ts = epoch(o.get("timestamp"))
                        if ts is None:
                            continue
                        if o.get("type") == "assistant" and not o.get("isSidechain"):
                            last = ts
                        elif last is not None and _typed(o):
                            if ts - last > WAIT:
                                out.append(ts - last)
                            last = None
                    except (ValueError, AttributeError):
                        continue
        except OSError:
            continue
        if last is not None and now - last > 86400:
            out.append(float("inf"))
    return out


def best_pings(gaps: list[float], read: float, write: float) -> int:
    """The number of pings that would have saved most over ``gaps`` (rates per input token)."""
    if len(gaps) < MIN_BREAKS:
        return DEFAULT_PINGS

    def saved(n: int) -> float:
        total = 0.0
        for gap in gaps:
            sent = n if gap == float("inf") else min(n, int(gap // WAIT))
            total -= sent * read
            if n and TTL < gap <= n * WAIT + TTL:
                total += write - read
        return total

    return max(range(MAX_PINGS + 1), key=lambda n: (saved(n), -n))


def _rates(model: str) -> tuple[float, float]:
    row, _ = prices.price_for(model)
    return row["cache_read"] / 1e6, row["input"] * prices.CACHE_WRITE_1H / 1e6


def _off(session_id: str, state: dict, why: str) -> None:
    state.update(on=False, why=why, nonce="")
    save(session_id, state)


def enabled(session_id: str) -> bool:
    return bool(settings.load_config().get("saver")) and modes.active("keepwarm", session_id)


def _why(session_id: str, state: dict, why: str) -> None:
    """Record why nothing is waiting, for ``saver status``."""
    state.update(why=why, nonce="")
    save(session_id, state)


def wait(payload: dict, projects: str = "", clock=time.time, sleep=time.sleep) -> str | None:
    """``Stop`` handler, run in the background. Returns the message to wake Claude with, or None."""
    sid = payload.get("session_id") or "unknown"
    if not enabled(sid) or os.environ.get("CLAUDE_CODE_ENTRYPOINT") == "sdk-cli":
        return None
    path = payload.get("transcript_path") or ""
    last = last_call(path)
    if not last:
        return None
    state = load(sid)
    if state.pop("pinged", False) and last["write"] > last["read"] / 4:
        state["broken"] = "the last ping rewrote the cache instead of reading it"
    if state.get("broken"):
        _why(sid, state, state["broken"])
        return None
    # The break starts over only at a prompt in the log that is not ours, so a ping can never
    # reset its own count.
    if last["typed"] and last["typed"] != state.get("typed"):
        state.update(typed=last["typed"], pings=0)
        state.pop("limit", None)
    if last["five_minute"]:
        _why(sid, state, "this session uses the 5-minute cache, not the 1-hour one")
        return None
    if last["context"] < MIN_CONTEXT:
        _why(sid, state, f"context is under {MIN_CONTEXT:,} tokens")
        return None
    if state.get("total_pings", 0) >= MAX_TOTAL:
        _why(sid, state, f"{MAX_TOTAL} pings already sent in this session")
        return None
    read, write = _rates(last["model"])
    if "limit" not in state:
        state["limit"] = best_pings(breaks(projects, clock()), read, write)
    if state.get("pings", 0) >= state["limit"]:
        _why(sid, state, f"your past breaks justify {state['limit']} pings per break")
        return None
    nonce = state["nonce"] = uuid.uuid4().hex
    state["why"] = ""
    save(sid, state)
    due = last["ts"] + WAIT
    while clock() < due:
        sleep(min(STEP, max(0.0, due - clock())))
        if load(sid).get("nonce") != nonce:  # a new turn, a new prompt or the session's end
            return None
    state = load(sid)
    now = last_call(path)
    if state.get("nonce") != nonce or not now or not enabled(sid):
        return None
    if clock() > now["ts"] + TTL - MARGIN:  # the machine slept through the window
        _why(sid, state, "the cache had expired when the timer woke (machine asleep?)")
        return None
    state["pings"] = state.get("pings", 0) + 1
    state["total_pings"] = state.get("total_pings", 0) + 1
    state["spent"] = state.get("spent", 0.0) + last["context"] * read
    state["pinged"] = True
    save(sid, state)
    return MESSAGE


def on_prompt(payload: dict) -> None:
    """``UserPromptSubmit``: a real prompt cancels the waiting timer. Our own ping does not."""
    sid = payload.get("session_id") or "unknown"
    state = load(sid)
    if state and MARK not in str(payload.get("prompt") or ""):
        state.update(nonce="", pinged=False)
        save(sid, state)


def on_end(payload: dict) -> None:
    """``SessionEnd``: nothing keeps waiting for a session that is gone."""
    _path(payload.get("session_id") or "unknown").unlink(missing_ok=True)


def nudge(now: float | None = None) -> str:
    """At a session start, with saver mode on and keep-warm off: say that it exists, at most once
    in 14 days. Someone who just switched it off is left alone for 14 days first."""
    config = settings.load_config()
    if not config.get("saver"):
        return ""
    now = time.time() if now is None else now
    on = modes.mode("keepwarm", config) != "off"
    chosen = "keepwarm" in (config.get("savers") or {})
    seen = settings.read_json("keepwarm_nudge.json").get("at")
    if not on and seen is not None and now - seen < NUDGE_EVERY:
        return ""
    settings.write_json("keepwarm_nudge.json", {"at": now})
    if on or (chosen and seen is None):
        return ""
    return (
        "TokenOps can keep this session's prompt cache warm while you take a break. It is off; "
        "turn it on with /tokenops:saver set keepwarm on (each ping uses some of your usage)."
    )


def note(session_id: str) -> str:
    """One line for ``saver status`` on what keep-warm did in this session, or ''."""
    if not session_id or not enabled(session_id):
        return ""
    state = load(session_id)
    parts = []
    if state.get("total_pings"):
        parts.append(
            f"{state['total_pings']} pings, about ${state.get('spent', 0):.2f} at API prices"
        )
    if state.get("why"):
        parts.append(f"not waiting: {state['why']}")
    return f"Keep-warm in this session: {'; '.join(parts)}." if parts else ""


def main(event: str) -> int:
    """Hook entry. Exit code 2 wakes Claude; anything else, and any error, does nothing."""
    try:
        payload = json.load(sys.stdin)
        if event == "Stop":
            home = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
            message = wait(payload, os.path.join(home, "projects"))
            if message:
                sys.stderr.write(message)
                return 2
        elif event == "SessionEnd":
            on_end(payload)
    except Exception:  # noqa: BLE001 - fail open
        return 0
    return 0
