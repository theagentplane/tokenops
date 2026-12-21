"""Prompts and the model calls each led to: pricing, breaks, causes and the report lines.

A surface's reader groups its calls under the prompt that started them (``Prompt``, ``Call``);
``rank`` then prices every call, marks the ones that came back to an expired prompt cache, and
tags each prompt's cause from the largest share of its cost:

* ``CACHE EXPIRED``  you came back after the prompt cache expired, so one call paid for the whole
                     conversation again: a cache write (Anthropic, 1.25x or 2x the input price)
                     or, where the cache has no write price (OpenAI, Gemini), uncached input at the
                     full input price instead of the cache-read price.
* ``HUGE CONTEXT``   the conversation is so long that re-reading it on every call dominates.
* ``LONG LOOP``      the model made 5 or more calls for one prompt, each re-reading the conversation.
* ``BIG NEW INPUT``  a large file or tool output entered the context.
* ``LONG REPLY``     most of the cost was the model's own output.

Counterfactuals are estimates from the same price table (ADR 0009) and only re-price the calls
that a break made expensive.
"""

from __future__ import annotations

import datetime as dt
import re
import statistics
from dataclasses import dataclass, field

from . import lifetime, surface
from .prices import CACHE_WRITE_1H, CACHE_WRITE_5M, price_for, usage_cost, write_tokens

FRESH_TOKENS = 30_000  # context after /clear: system prompt, tools, a short note
SUMMARY_OUT = 3_000  # tokens /compact writes as its summary
BIG_WRITE = 20_000
HUGE_CONTEXT = 150_000
LOOP_CALLS = 5  # fewer calls than this for one prompt are not a loop
_SECRET = re.compile(r"\b(?=[A-Za-z0-9_\-]*\d)[A-Za-z0-9_\-]{24,}\b")
_COLOR = {
    "CACHE EXPIRED": "31",
    "HUGE CONTEXT": "33",
    "LONG LOOP": "33",
    "BIG NEW INPUT": "35",
    "LONG REPLY": "36",
}


@dataclass
class Call:
    """One model call: one request to the model and its reply."""

    ts: float
    cost: float
    model: str
    usage: dict
    gap: float | None  # seconds since the previous call in the same session
    sub: bool = False  # made by a subagent
    #: Model calls this record stands for: 1, except where an agent reports a whole turn's
    #: usage at once (Cursor), and ``ctx`` is then the average per call.
    n: int = 1
    ctx: int = 0  # tokens of conversation this call sent
    expired: bool = False  # the cache had expired, so the conversation was paid for again
    ttl: int = 3600
    before: float = 0.0  # this call's estimated cost had you compacted before the break
    fresh: float = 0.0  # ... had you cleared and pasted a short note


@dataclass
class Prompt:
    """Something you typed, and every model call it led to (subagents included)."""

    ts: float | None
    text: str
    project: str
    session: str = ""  # the session (log file) the prompt was typed in
    calls: list[Call] = field(default_factory=list)
    cause: str = ""
    detail: list[str] = field(default_factory=list)
    better: str = ""
    window_share: float = 0.0
    times_median: float = 0.0

    @property
    def cost(self) -> float:
        return sum(c.cost for c in self.calls)

    @property
    def avoidable(self) -> float:
        return sum(c.cost - c.before for c in self.calls if c.expired)


def new_call(
    ts: float,
    model: str,
    usage: dict,
    gap: float | None,
    sub: bool = False,
    n: int = 1,
    ttl: int | None = None,
) -> Call:
    """A priced call, with breaks marked. ``n``: model calls it stands for (``Call.n``);
    ``ttl``: the cache lifetime the agent's log gives for this call, in seconds, if it does."""
    cost = usage_cost(model, usage, usage.get("speed"))[0]
    call = Call(ts, cost, model, usage, gap, sub, max(1, n))
    _price(call, ttl)
    return call


def rebuy_tokens(call: Call) -> int:
    """Tokens this call paid full price for: cache writes, or uncached input without them."""
    w5, w1 = write_tokens(call.usage)
    if surface.current().cache_writes:
        return w5 + w1
    return w5 + w1 + (call.usage.get("input_tokens") or 0)


def rebuy_usd(call: Call) -> float:
    """What the break cost on this call: its cache writes, or its uncached input."""
    p = price_for(call.model)[0]
    w5, w1 = write_tokens(call.usage)
    usd = (w5 * CACHE_WRITE_5M + w1 * CACHE_WRITE_1H) * p["input"] / 1e6
    if not surface.current().cache_writes:
        usd += (call.usage.get("input_tokens") or 0) * p["input"] / 1e6
    return usd


def _price(call: Call, logged_ttl: int | None = None) -> None:
    p, _ = price_for(call.model)
    u = call.usage
    w5, w1 = write_tokens(u)
    write = w5 + w1
    sent = write + (u.get("cache_read_input_tokens") or 0) + (u.get("input_tokens") or 0)
    call.ctx = sent // call.n
    s = surface.current()
    if s.cache_writes:
        call.ttl = 3600 if w1 >= w5 else 300
        mult = CACHE_WRITE_1H if w1 >= w5 else CACHE_WRITE_5M
    else:
        call.ttl, mult = lifetime.ttl_for(call.model), 1.0
    if logged_ttl and logged_ttl > 0:  # the agent's log knows best
        call.ttl = int(logged_ttl)
    rebuy = rebuy_tokens(call)
    call.expired = bool(
        call.gap and call.gap > call.ttl and rebuy >= BIG_WRITE and rebuy >= 0.5 * call.ctx
    )
    if call.expired:
        out = (u.get("output_tokens") or 0) * p["output"] / 1e6
        call.fresh = min(call.ctx, FRESH_TOKENS) * mult * p["input"] / 1e6 + out
        call.before = call.fresh + call.ctx * p["cache_read"] / 1e6
        call.before += SUMMARY_OUT * p["output"] / 1e6


def _explain(p: Prompt, kept: int = 0) -> None:
    """Tag ``p`` with its cause; ``kept`` is the context its session still had after compacting."""
    s = surface.current()
    buckets = {"CACHE EXPIRED": 0.0, "reads": 0.0, "LONG REPLY": 0.0, "BIG NEW INPUT": 0.0}
    for c in p.calls:
        if c.expired:
            buckets["CACHE EXPIRED"] += c.cost
            continue
        price, _ = price_for(c.model)
        reads = (c.usage.get("cache_read_input_tokens") or 0) * price["cache_read"] / 1e6
        out = (c.usage.get("output_tokens") or 0) * price["output"] / 1e6
        buckets["reads"] += reads
        buckets["LONG REPLY"] += out
        buckets["BIG NEW INPUT"] += max(0.0, c.cost - reads - out)
    cause = max(buckets, key=lambda b: buckets[b])
    n = sum(c.n for c in p.calls)
    peak = max(c.ctx for c in p.calls)
    if cause == "reads" and peak < HUGE_CONTEXT and n < LOOP_CALLS:
        cause = max(("LONG REPLY", "BIG NEW INPUT"), key=lambda b: buckets[b])
    if cause == "CACHE EXPIRED":
        e = max((c for c in p.calls if c.expired), key=lambda c: c.cost)
        if s.cache_writes:
            mult = "2x" if e.ttl == 3600 else "1.25x"
            how = [
                f"away {_dur(e.gap or 0)}, past the {_dur(e.ttl)} cache: one call re-wrote your",
                f"whole {_k(e.ctx)}-token conversation to the cache at {mult} the input price",
            ]
        else:
            price, _ = price_for(e.model)
            times = price["input"] / (price["cache_read"] or price["input"])
            how = [
                f"away {_dur(e.gap or 0)}, past the ~{_dur(e.ttl)} cache: one call re-sent your",
                f"whole {_k(e.ctx)}-token conversation uncached, at {times:,.0f}x the cached price",
            ]
        p.detail = how
        compact = p.cost - sum(c.cost - c.before for c in p.calls if c.expired)
        clear = p.cost - sum(c.cost - c.fresh for c in p.calls if c.expired)
        times = f" ({p.cost / compact:,.0f}x less)" if p.cost >= 2 * compact > 0 else ""
        first = f"{s.compact} before leaving ~${compact:,.2f}{times} | " if compact < p.cost else ""
        p.better = f"{first}{s.clear} + note ~${clear:,.2f}"
    elif cause == "reads" and peak >= HUGE_CONTEXT:
        cause = "HUGE CONTEXT"
        price, _ = price_for(p.calls[0].model)
        after = p.cost - buckets["reads"] + n * FRESH_TOKENS * price["cache_read"] / 1e6
        p.detail = [f"every call re-read a conversation of up to {_k(peak)} tokens"]
        p.better = f"the same calls after {s.compact} ~${after:,.2f}"
        if kept:  # compacting already happened here and left a large context
            p.detail.append(f"this session already compacted, and kept ~{_k(kept)} tokens")
            p.better = f"{s.clear} + a short note for the next task ~${after:,.2f}"
    elif cause == "reads":
        cause = "LONG LOOP"
        p.detail = [f"{n} calls for one prompt, each re-reading the conversation"]
        p.better = "ask for one step at a time, or say when to stop"
    elif cause == "LONG REPLY":
        out = sum(c.usage.get("output_tokens") or 0 for c in p.calls)
        p.detail = [f"{s.model} wrote {_k(out)} tokens of output"]
        p.better = "ask for a shorter answer, or lower the effort level"
    else:
        new = sum(rebuy_tokens(c) for c in p.calls if not c.expired)
        p.detail = [f"{_k(new)} new tokens entered the context"]
        p.better = "read part of a large file or log (head, grep) instead of all of it"
    p.cause = cause


def rank(prompts: list[Prompt], cutoff: float, top: int = 3) -> tuple[list[Prompt], list[Prompt]]:
    """(top prompts by cost, all prompts with calls since ``cutoff``), each explained."""
    for p in prompts:
        p.calls = [c for c in p.calls if c.ts >= cutoff]
    prompts = sorted((p for p in prompts if p.calls), key=lambda p: p.ts or 0)
    if not prompts:
        return [], []
    median = statistics.median(p.cost for p in prompts) or 1e-9
    windows: list[list[Prompt]] = []
    span = surface.current().window_s
    for p in prompts:
        if not windows or (p.ts or 0) - (windows[-1][0].ts or 0) > span:
            windows.append([])
        windows[-1].append(p)
    for w in windows:
        total = sum(p.cost for p in w) or 1e-9
        for p in w:
            p.window_share = p.cost / total
            p.times_median = p.cost / median
    from .checks import KEPT, compactions  # late: checks builds on this module

    kept: dict[str, int] = {}
    for c in compactions(prompts):
        if c.after >= KEPT:
            kept[c.session] = max(kept.get(c.session, 0), c.after)
    for p in prompts:
        _explain(p, kept.get(p.session, 0))
    return sorted(prompts, key=lambda p: p.cost, reverse=True)[:top], prompts


def usd(x: float) -> str:
    """Dollars, with enough digits that amounts under a cent are not shown as $0.00."""
    return f"${x:,.2f}" if x >= 0.01 or x == 0 else f"${x:.4f}"


def spend(x: float) -> str:
    """Dollars, led by the agent's billing unit when it has one: ``36 AI credits ($0.36)``."""
    unit, rate = surface.current().credit
    if not unit or not rate:
        return usd(x)
    n = x / rate
    return f"{n:,.0f} {unit} ({usd(x)})" if n >= 10 else f"{n:,.2g} {unit} ({usd(x)})"


def _k(tokens: int) -> str:
    return f"{tokens / 1000:,.0f}k" if tokens >= 500 else f"{tokens:,}"


def _n(count: int, noun: str) -> str:
    return f"{count:,} {noun}{'' if count == 1 else 's'}"


def _dur(s: float) -> str:
    h, m = divmod(int(s) // 60, 60)
    if h and m:
        return f"{h}h {m:02d}m"
    return f"{h}h" if h else f"{m}m"


def _clip(prompt: str, redact: bool, width: int = 40) -> str:
    if redact or not prompt:
        return "(prompt hidden)" if prompt else "(no typed prompt)"
    p = _SECRET.sub("***", prompt)
    return '"' + (p if len(p) <= width else p[: width - 3].rstrip() + "...") + '"'


def prompt_lines(
    worst: list[Prompt], redact: bool = False, color: bool = False, ascii_only: bool = False
) -> list[str]:
    """The report lines for the most expensive prompts, one block each."""

    def c(code: str, s: str) -> str:
        return f"\033[{code}m{s}\033[0m" if color else s

    full, empty = ("#", ".") if ascii_only else ("█", "░")
    window = surface.current().window
    names: dict[str, str] = {}
    for p in worst:  # with --redact, projects become "project A", "project B", ...
        names.setdefault(p.project, f"project {chr(65 + len(names) % 26)}")
    label = {k: (v if redact else k[:18]) for k, v in names.items()}
    pad = max((len(v) for v in label.values()), default=0)
    lines: list[str] = []
    for i, p in enumerate(worst, 1):
        when = dt.datetime.fromtimestamp(p.ts or 0).strftime("%a %H:%M")
        filled = max(1, round(20 * p.window_share))
        bar = full * filled + empty * (20 - filled)
        subs = sum(x.sub for x in p.calls)
        calls = _n(sum(x.n for x in p.calls), "model call")
        if subs:
            calls += f" ({subs} by subagents)"
        tag = _COLOR[p.cause]
        lines += [
            f"  {c('1', f'#{i}')}  {c('2', when)}  {c('34', label[p.project].ljust(pad))}"
            f"  {_clip(p.text, redact)}",
            f"      {c(tag, bar)} {c('1', f'{100 * p.window_share:.0f}%')} of that {window}"
            f"  {c('2', '|')}  {p.times_median:,.0f}x your typical prompt",
            f"      {c(tag + ';1', p.cause)}  {p.detail[0]}",
        ]
        lines += [f"      {' ' * len(p.cause)}  {d}" for d in p.detail[1:]]
        lines += [
            f"      {c('2', f'{calls}, paid {spend(p.cost)}  ->  ')}{c('32', p.better)}",
            "",
        ]
    return lines
