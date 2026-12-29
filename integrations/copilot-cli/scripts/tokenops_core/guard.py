"""Resume guard: hold the first message to a session whose prompt cache has expired.

After a break longer than the cache lifetime, the next message pays for the whole conversation
again: a cache write at 1.25x or 2x the input price (Anthropic), or uncached input at the full
input price instead of the cache-read price (OpenAI, Gemini). The guard holds that message once,
says what it will cost and offers cheaper ways on. Sending it again goes through, so it never
traps anyone. Each surface finds the last response (``last``) and turns the reason into its own
hook answer.

Only a person can send a message again, so the guard never holds one that no person typed
(``automated``): a brief or relay another program sent, a background task reporting back, a
cloud session, a headless or SDK run. Held, such a message would never run.
"""

from __future__ import annotations

import os
import re
import time

from . import settings, surface
from .prices import CACHE_WRITE_1H, CACHE_WRITE_5M, price_for

MIN_CONTEXT_TOKENS = int(os.environ.get("TOKENOPS_GUARD_MIN_TOKENS", "50000"))

#: Set when a session has no person at a keyboard: Claude Code sets ``CLAUDE_CODE_REMOTE`` in a
#: cloud session; ``TOKENOPS_AUTOMATED`` lets a scheduler or CI job say so for any agent. Remote
#: Control is not one of them: a person typing there can send again, and briefs another program
#: sends arrive tagged, which ``automated`` reads from the prompt.
AUTOMATED_ENV = ("TOKENOPS_AUTOMATED", "CLAUDE_CODE_REMOTE")
#: Claude Code entrypoints with no terminal to type in: ``-p`` and the Agent SDK (``sdk-cli``,
#: ``sdk-ts``, ``sdk-py``), and claude.ai's cloud sessions (``remote``, ``remote_projects``).
AUTOMATED_ENTRYPOINTS = ("sdk", "remote")
_TAG = re.compile(r"<([a-z][\w-]*)\b[^>]*>.*?</\1>", re.S)
#: Blocks an agent adds to a message a person typed; any other tag makes a turn of its own, as
#: the Claude Code doctor reads it: a background task's report, a wake, a relay, a teammate.
_ADDED_TAGS = {
    *("system-reminder", "user-prompt-submit-hook"),
    *("command-name", "command-message", "command-args"),
    *("local-command-stdout", "local-command-stderr", "local-command-caveat"),
}


def automated(prompt: str = "", env: dict | None = None) -> bool:
    """Whether no person typed this message, so nobody could send it again once held."""
    env = os.environ if env is None else env
    if any(env.get(k, "").strip().lower() not in ("", "0", "false") for k in AUTOMATED_ENV):
        return True
    if env.get("CLAUDE_CODE_ENTRYPOINT", "").lower().startswith(AUTOMATED_ENTRYPOINTS):
        return True
    # Nothing but tagged blocks, one of them not an agent's add-on: a program wrote it.
    tags = [m.group(1) for m in _TAG.finditer(prompt)]
    return not _TAG.sub("", prompt).strip() and any(t not in _ADDED_TAGS for t in tags)


def hold(last: dict | None, session_id: str, now: float | None = None) -> str | None:
    """The reason to hold this prompt, or None to let it through.

    ``last`` is the session's newest main-thread response: ``ts`` (epoch seconds), ``model``,
    ``context`` (tokens it sent) and ``ttl`` (the cache lifetime it wrote to, in seconds).
    ``hold_after`` (seconds), if there, replaces ``ttl`` where the cache usually outlives it; the
    message then says "probably", since nothing in the log proves the cache is gone.
    """
    if not settings.load_config().get("saver"):
        return None
    now = time.time() if now is None else now
    if not last or last["context"] < MIN_CONTEXT_TOKENS:
        return None
    if now - last["ts"] <= (last.get("hold_after") or last["ttl"]):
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
    expired = "has probably expired" if last.get("hold_after") else "expired"
    if s.guard_new_first:
        ways = (
            f"  - Cheapest: {s.clear} and paste a 3-line summary of where you were.\n"
            "  - Or send the same message again to continue here. "
            f"{s.compact} now reads the whole conversation uncached too."
        )
    else:
        ways = (
            "  - Send the same message again to continue anyway.\n"
            f"  - Or run {s.compact} first: it keeps the gist in far fewer tokens.\n"
            f"  - Or {s.clear} and paste a 3-line summary of where you were (cheapest)."
        )
    return (
        f"TokenOps: this session's cache {expired} ({away} since the last reply). Sending now "
        + how.format(k=f"{last['context'] / 1000:,.0f}")
        + f": about ${cold:.2f} API-equivalent, against ${warm:.2f} while the cache was warm.\n"
        + ways
    )
