"""Resume guard: hold the first message to a session whose prompt cache has expired.

After a break longer than the cache lifetime, the next message pays for the whole conversation
again: a cache write at 1.25x or 2x the input price (Anthropic), or uncached input at the full
input price instead of the cache-read price (OpenAI, Gemini). The guard holds that message once,
says what it will cost and offers cheaper ways on. Sending it again goes through, so it never
traps anyone. Each surface finds the last response (``last``) and turns the reason into its own
hook answer.
"""

from __future__ import annotations

import os
import time

from . import settings, surface
from .prices import CACHE_WRITE_1H, CACHE_WRITE_5M, price_for

MIN_CONTEXT_TOKENS = int(os.environ.get("TOKENOPS_GUARD_MIN_TOKENS", "50000"))


def hold(last: dict | None, session_id: str, now: float | None = None) -> str | None:
    """The reason to hold this prompt, or None to let it through.

    ``last`` is the session's newest main-thread response: ``ts`` (epoch seconds), ``model``,
    ``context`` (tokens it sent) and ``ttl`` (the cache lifetime it wrote to, in seconds).
    """
    if not settings.load_config().get("saver"):
        return None
    now = time.time() if now is None else now
    if not last or last["context"] < MIN_CONTEXT_TOKENS or now - last["ts"] <= last["ttl"]:
        return None
    sid = session_id or "unknown"
    state = settings.load_session(sid)
    if state.get("guard_warned_for") == last["ts"]:
        return None  # second send: the user chose to go on
    state["guard_warned_for"] = last["ts"]
    settings.save_session(sid, state)

    s = surface.current()
    p, _ = price_for(last["model"])
    if s.cache_writes:
        write = CACHE_WRITE_1H if last["ttl"] == 3600 else CACHE_WRITE_5M
        how = "re-reads {k}k tokens at the cache-write price"
    else:
        write = 1.0
        how = "re-sends {k}k tokens uncached, at the full input price"
    cold = last["context"] * p["input"] * write / 1e6
    warm = last["context"] * p["cache_read"] / 1e6
    hours = (now - last["ts"]) / 3600
    away = f"{hours:.1f} h" if hours >= 1 else f"{(now - last['ts']) / 60:.0f} min"
    return (
        f"TokenOps: this session's cache expired ({away} since the last reply). Sending now "
        + how.format(k=f"{last['context'] / 1000:,.0f}")
        + f": about ${cold:.2f} API-equivalent, against ${warm:.2f} while the cache was warm.\n"
        "  - Send the same message again to continue anyway.\n"
        f"  - Or run {s.compact} first: it keeps the gist in far fewer tokens.\n"
        f"  - Or {s.clear} and paste a 3-line summary of where you were (cheapest)."
    )
