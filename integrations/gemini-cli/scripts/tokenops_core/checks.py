"""Checks that look across calls, not at one prompt: sessions, fixed overhead, round trips,
compaction and the cache lifetime.

Each works from the calls a surface's reader already produced (``calls.Prompt``), so every agent
gets them:

* **Sessions.** Cost, calls and peak context per session (log file), and picking one session
  for a report of its own.
* **Fixed overhead.** The system prompt, tool definitions and memory files are sent before the
  conversation on every call. A session's smallest context is an upper bound for them; that
  share of each call's input cost is what they cost.
* **Round trips.** Calls that added little (a short command and its output) but re-read a large
  context. Many of them is a long loop of small tool calls.
* **Compaction.** A call whose context is far smaller than the one before it in the same
  session. If context stays large after it, compacting again will not help much.
* **Cache lifetime.** A 1-hour cache write costs 2x the input price, a 5-minute one 1.25x. The
  1-hour premium pays off only when calls pause 5 to 60 minutes; compare the two from the gaps.

Dollars are re-priced from the same price table (ADR 0009).
"""

from __future__ import annotations

import os
import re
import statistics
from collections import defaultdict
from dataclasses import dataclass

from . import surface
from .calls import Call, Prompt
from .prices import CACHE_WRITE_1H, CACHE_WRITE_5M, price_for, write_tokens

SHORT_TTL, LONG_TTL = 300, 3600
ROUND_TRIP_NEW = 2_000  # a round trip adds fewer new tokens than this ...
ROUND_TRIP_OUT = 1_000  # ... writes less output than this ...
ROUND_TRIP_CTX = 50_000  # ... and re-reads at least this much context
COMPACT_FROM = 50_000  # a drop counts as compaction only from a context at least this large
COMPACT_DROP = 0.6  # ... to at most this share of it
KEPT = 100_000  # compaction that leaves at least this much context barely helps


@dataclass
class SessionRow:
    session: str
    short: str
    project: str
    start: float
    cost: float
    calls: int
    prompts: int
    peak: int
    first: str  # the first typed prompt


@dataclass
class Compaction:
    session: str
    before: int
    after: int


@dataclass
class CacheLifetime:
    premium_1h: float  # what 1-hour writes cost over the same writes at 5 minutes
    saved_1h: float  # what calls 5 to 60 minutes apart would have re-written with a 5-minute cache
    rewrites_5m: float  # what 5-minute re-writes after a 5 to 60 minute gap cost over a cache read
    premium_5m_to_1h: float  # what the 5-minute writes would have cost extra at 1 hour


# Log files whose name is the same in every session: the session is named by a folder above them
# (Antigravity: brain/<id>/.system_generated/logs/transcript_full.jsonl; Copilot:
# session-state/<id>/events.jsonl).
_SHARED_NAMES = {"transcript_full", "transcript", "events"}
_SKIP_DIRS = {"logs", ".system_generated"}


def _session_name(session: str) -> str:
    """The log file's name, or its session folder's when the file name is the same in every
    session."""
    parts = [p for p in re.split(r"[\\/]", session) if p]
    stem = os.path.splitext(parts[-1])[0] if parts else ""
    if stem in _SHARED_NAMES:
        folders = [p for p in parts[:-1] if p not in _SKIP_DIRS]
        stem = folders[-1] if folders else stem
    return stem


def short_id(session: str) -> str:
    """The last 8 characters of the session's name: unique enough, and safe to show."""
    stem = _session_name(session)
    return stem[-8:] or stem


def by_session(prompts: list[Prompt]) -> list[SessionRow]:
    """Sessions, most expensive first."""
    groups: dict[str, list[Prompt]] = defaultdict(list)
    for p in prompts:
        groups[p.session].append(p)
    rows = []
    for session, ps in groups.items():
        calls = [c for p in ps for c in p.calls]
        first = next((p.text for p in sorted(ps, key=lambda p: p.ts or 0) if p.text), "")
        rows.append(
            SessionRow(
                session=session,
                short=short_id(session),
                project=ps[0].project,
                start=min([c.ts for c in calls] + [p.ts for p in ps if p.ts]),
                cost=sum(c.cost for c in calls),
                calls=sum(c.n for c in calls),
                prompts=len(ps),
                peak=max(c.ctx for c in calls),
                first=first,
            )
        )
    return sorted(rows, key=lambda r: r.cost, reverse=True)


def pick(prompts: list[Prompt], key: str) -> list[Prompt]:
    """The prompts of one session: ``last`` (newest call), or an id from the sessions table."""
    if not prompts:
        return []
    if key == "last":
        newest = max(prompts, key=lambda p: max(c.ts for c in p.calls))
        return [p for p in prompts if p.session == newest.session]
    sessions = {p.session for p in prompts}
    stem = {s: _session_name(s) for s in sessions}
    match = [s for s in sessions if stem[s].endswith(key) or stem[s].startswith(key)]
    return [p for p in prompts if p.session in match] if len(match) == 1 else []


def _streams(prompts: list[Prompt]) -> dict[tuple[str, bool], list[Call]]:
    """Calls per (session, made by a subagent), in time order."""
    out: dict[tuple[str, bool], list[Call]] = defaultdict(list)
    for p in prompts:
        for c in p.calls:
            out[(p.session, c.sub)].append(c)
    for calls in out.values():
        calls.sort(key=lambda c: c.ts)
    return out


def floor(calls: list[Call]) -> int:
    """The smallest context the session's main model sent: what every call carries at least."""
    if len(calls) < 3:
        return 0
    model = statistics.mode(c.model for c in calls)
    return min((c.ctx for c in calls if c.model == model and c.ctx), default=0)


def _input_cost(c: Call) -> float:
    out = (c.usage.get("output_tokens") or 0) * price_for(c.model)[0]["output"] / 1e6
    return max(0.0, c.cost - out)


def overhead(prompts: list[Prompt]) -> tuple[float, int]:
    """(USD spent re-sending the fixed part of every call, its tokens in the costliest session)."""
    usd = 0.0
    tokens: dict[str, int] = {}
    cost: dict[str, float] = defaultdict(float)
    for (session, sub), calls in _streams(prompts).items():
        base = floor(calls)
        if not sub:
            tokens[session] = base
        for c in calls:
            cost[session] += c.cost
            if base and c.ctx:
                usd += _input_cost(c) * min(base, c.ctx) / c.ctx
    top = max(cost, key=lambda s: cost[s], default="")
    return usd, tokens.get(top, 0)


def round_trips(prompts: list[Prompt]) -> tuple[int, float, int]:
    """(count, USD, mean context) of calls that added little but re-read a large context."""
    hits = []
    for p in prompts:
        for c in p.calls:
            u = c.usage
            new = sum(write_tokens(u)) + (u.get("input_tokens") or 0)
            if (
                not c.expired
                and c.ctx >= ROUND_TRIP_CTX
                and new < ROUND_TRIP_NEW
                and (u.get("output_tokens") or 0) < ROUND_TRIP_OUT
            ):
                hits.append(c)
    mean = round(statistics.mean(c.ctx for c in hits)) if hits else 0
    return len(hits), sum(c.cost for c in hits), mean


def compactions(prompts: list[Prompt]) -> list[Compaction]:
    """Each time a session's main context fell to a fraction of the call before."""
    out = []
    for (session, sub), calls in _streams(prompts).items():
        if sub:
            continue
        for prev, c in zip(calls, calls[1:]):
            if prev.ctx >= COMPACT_FROM and c.ctx <= COMPACT_DROP * prev.ctx:
                out.append(Compaction(session, prev.ctx, c.ctx))
    return out


def cache_lifetime(prompts: list[Prompt]) -> CacheLifetime:
    """Both sides of the 1-hour cache, from the writes and the gaps between calls."""
    if not surface.current().cache_writes:
        return CacheLifetime(0.0, 0.0, 0.0, 0.0)
    extra = CACHE_WRITE_1H - CACHE_WRITE_5M
    premium_1h = saved_1h = rewrites_5m = premium_5m = 0.0
    for p in prompts:
        for c in p.calls:
            price = price_for(c.model)[0]
            w5, w1 = write_tokens(c.usage)
            premium_1h += w1 * extra * price["input"] / 1e6
            premium_5m += w5 * extra * price["input"] / 1e6
            if not c.gap or not SHORT_TTL < c.gap <= LONG_TTL:
                continue
            per_token = (CACHE_WRITE_5M * price["input"] - price["cache_read"]) / 1e6
            if c.ttl == LONG_TTL and not c.expired:  # a 5-minute cache would have expired
                saved_1h += (c.usage.get("cache_read_input_tokens") or 0) * per_token
            elif c.ttl == SHORT_TTL and c.expired:  # a 1-hour cache would still have held
                rewrites_5m += w5 * per_token
    return CacheLifetime(premium_1h, saved_1h, rewrites_5m, premium_5m)
