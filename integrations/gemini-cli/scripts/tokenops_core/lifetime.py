"""How long a model's prompt cache lives, when the agent's log does not say.

Who sets the lifetime: the provider offers it (and its default), and whoever builds the request
picks from what the provider offers. Agents that call the provider themselves (Claude Code, Codex,
opencode, Pi, Qwen Code) choose it in the client; agents that route calls through their own
service (Copilot, Cursor) choose it on that service. So the best source is the agent's own log,
per call (Copilot writes ``cacheExpiresAt``; Claude Code's cache writes say 5 minutes or 1 hour).
Next best is the provider's documented default for the model, below; the surface's ``ttl`` is
the last resort.

Provider defaults, checked 2026-12-21:

* Anthropic: 5 minutes, refreshed on every hit; the caller may ask for 1 hour (2x write price).
* OpenAI GPT-5.6 and later: 30 minutes, refreshed on a read; the caller may ask for 12 hours.
* OpenAI before GPT-5.6: in memory "around 5 to 10 minutes of inactivity, up to one hour";
  the caller may ask for 24-hour retention.
* Google Gemini, xAI Grok: implicit caches with no documented lifetime; 5 minutes is a guess.
"""

from __future__ import annotations

import re

from . import surface

MINUTE = 60
_GPT = re.compile(r"^(?:openai/)?gpt-(\d+)(?:[.-](\d+)(?![a-z]))?")
_OPENAI_OLD = re.compile(r"^(?:openai/)?(?:o\d|codex-)")


def provider_ttl(model: str) -> int | None:
    """The provider's default cache lifetime for ``model`` in seconds, or None if unknown."""
    m = (model or "").strip().lower()
    if m.startswith(("claude-", "anthropic/")):
        return 5 * MINUTE
    g = _GPT.match(m)
    if g:
        major, minor = int(g[1]), int(g[2] or 0)
        return 30 * MINUTE if (major, minor) >= (5, 6) else 10 * MINUTE
    if _OPENAI_OLD.match(m):
        return 10 * MINUTE
    return None


def ttl_for(model: str, logged: int | None = None) -> int:
    """The cache lifetime to judge a call by: the log's, the provider's, then the surface's."""
    if logged and logged > 0:
        return int(logged)
    return provider_ttl(model) or surface.current().ttl
