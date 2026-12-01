"""Your prompts, each with every model call it led to, read once for the whole doctor report.

One prompt you type can make many model calls (tool use, subagents). This groups the calls
under the prompt that started them, prices each call, marks the ones that came back to an
expired prompt cache, and tags each prompt's cause from the largest share of its cost:

* ``CACHE EXPIRED``  you came back after the prompt cache expired, so one call wrote the whole
                     conversation to the cache again (2x the input price on the 1-hour cache).
* ``HUGE CONTEXT``   the conversation is so long that re-reading it on every call dominates.
* ``LONG LOOP``      Claude made many calls for one prompt, each re-reading the conversation.
* ``BIG NEW INPUT``  a large file or tool output entered the context.
* ``LONG REPLY``     most of the cost was Claude's own output.

Counterfactuals are estimates from the same price table (ADR 0009) and only re-price the calls
that a break made expensive. Forked sessions copy their parent's history into a new file, so
each call is counted once across all files.
"""

from __future__ import annotations

import bisect
import datetime as dt
import glob
import json
import os
import re
import statistics
import time
from dataclasses import dataclass, field

from .prices import CACHE_WRITE_1H, CACHE_WRITE_5M, price_for, usage_cost, write_tokens

WINDOW_S = 5 * 3600  # Claude plans meter usage in 5-hour windows
FRESH_TOKENS = 30_000  # context after /clear: system prompt, tools, a short note
SUMMARY_OUT = 3_000  # tokens /compact writes as its summary
BIG_WRITE = 20_000
HUGE_CONTEXT = 150_000
_NOISE = ("<", "Caveat:", "This session is being continued", "[Request interrupted")
_SECRET = re.compile(r"\b(?=[A-Za-z0-9_\-]*\d)[A-Za-z0-9_\-]{24,}\b")
_TAG = re.compile(r"<([a-z][\w-]*)\b[^>]*>.*?</\1>", re.S)
_COLOR = {
    "CACHE EXPIRED": "31",
    "HUGE CONTEXT": "33",
    "LONG LOOP": "33",
    "BIG NEW INPUT": "35",
    "LONG REPLY": "36",
}


@dataclass
class Call:
    """One model call: one request to Claude and its reply."""

    ts: float
    cost: float
    model: str
    usage: dict
    gap: float | None  # seconds since the previous call in the same transcript
    sub: bool = False  # made by a subagent
    ctx: int = 0  # tokens of conversation this call sent
    expired: bool = False  # the cache had expired, so the conversation was written again
    ttl: int = 3600
    before: float = 0.0  # this call's estimated cost had you run /compact before the break
    fresh: float = 0.0  # ... had you run /clear and pasted a short note


@dataclass
class Prompt:
    """Something you typed, and every model call it led to (subagents included)."""

    ts: float | None
    text: str
    project: str
    session: str = ""  # the transcript file the prompt was typed in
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
    return None if not text or text.startswith(_NOISE) else text


def _project(cwd: str | None, path: str) -> str:
    if cwd:
        return os.path.basename(cwd.rstrip("\\/")) or cwd
    folder = os.path.basename(os.path.dirname(path))  # e.g. C--Users-me-src-myapp
    return folder.rsplit("-", 1)[-1] or folder


def _price(call: Call) -> None:
    p, _ = price_for(call.model)
    u = call.usage
    w5, w1 = write_tokens(u)
    write = w5 + w1
    call.ctx = write + (u.get("cache_read_input_tokens") or 0) + (u.get("input_tokens") or 0)
    call.ttl = 3600 if w1 >= w5 else 300
    call.expired = bool(
        call.gap and call.gap > call.ttl and write >= BIG_WRITE and write >= 0.5 * call.ctx
    )
    if call.expired:
        mult = CACHE_WRITE_1H if w1 >= w5 else CACHE_WRITE_5M
        out = (u.get("output_tokens") or 0) * p["output"] / 1e6
        call.fresh = min(call.ctx, FRESH_TOKENS) * mult * p["input"] / 1e6 + out
        call.before = call.fresh + call.ctx * p["cache_read"] / 1e6
        call.before += SUMMARY_OUT * p["output"] / 1e6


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
        call = Call(t, usage_cost(model, usage, usage.get("speed"))[0], model, usage, gap, sub)
        _price(call)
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


def _explain(p: Prompt) -> None:
    buckets = {"CACHE EXPIRED": 0.0, "reads": 0.0, "LONG REPLY": 0.0, "BIG NEW INPUT": 0.0}
    read_tokens = 0
    for c in p.calls:
        if c.expired:
            buckets["CACHE EXPIRED"] += c.cost
            continue
        price, _ = price_for(c.model)
        reads = (c.usage.get("cache_read_input_tokens") or 0) * price["cache_read"] / 1e6
        out = (c.usage.get("output_tokens") or 0) * price["output"] / 1e6
        read_tokens += c.usage.get("cache_read_input_tokens") or 0
        buckets["reads"] += reads
        buckets["LONG REPLY"] += out
        buckets["BIG NEW INPUT"] += max(0.0, c.cost - reads - out)
    cause = max(buckets, key=lambda b: buckets[b])
    n = len(p.calls)
    peak = max(c.ctx for c in p.calls)
    if cause == "CACHE EXPIRED":
        e = max((c for c in p.calls if c.expired), key=lambda c: c.cost)
        mult = "2x" if e.ttl == 3600 else "1.25x"
        p.detail = [
            f"away {_dur(e.gap or 0)}, past the {_dur(e.ttl)} cache: one call re-wrote your",
            f"whole {_k(e.ctx)}-token conversation to the cache at {mult} the input price",
        ]
        compact = p.cost - sum(c.cost - c.before for c in p.calls if c.expired)
        clear = p.cost - sum(c.cost - c.fresh for c in p.calls if c.expired)
        times = f" ({p.cost / compact:,.0f}x less)" if p.cost >= 2 * compact > 0 else ""
        p.better = f"/compact before leaving ~${compact:,.2f}{times} | /clear + note ~${clear:,.2f}"
    elif cause == "reads" and peak >= HUGE_CONTEXT:
        cause = "HUGE CONTEXT"
        price, _ = price_for(p.calls[0].model)
        after = p.cost - buckets["reads"] + n * FRESH_TOKENS * price["cache_read"] / 1e6
        p.detail = [f"every call re-read a conversation of up to {_k(peak)} tokens"]
        p.better = f"the same calls after /compact ~${after:,.2f}"
    elif cause == "reads":
        cause = "LONG LOOP"
        p.detail = [f"{n} calls for one prompt, each re-reading the conversation"]
        p.better = "ask for one step at a time, or say when to stop"
    elif cause == "LONG REPLY":
        out = sum(c.usage.get("output_tokens") or 0 for c in p.calls)
        p.detail = [f"Claude wrote {_k(out)} tokens of output"]
        p.better = "ask for a shorter answer, or lower the effort level"
    else:
        new = sum(sum(write_tokens(c.usage)) for c in p.calls if not c.expired)
        p.detail = [f"{_k(new)} new tokens entered the context"]
        p.better = "read part of a large file or log (head, grep) instead of all of it"
    p.cause = cause


def _k(tokens: int) -> str:
    return f"{tokens / 1000:,.0f}k"


def _n(count: int, noun: str) -> str:
    return f"{count:,} {noun}{'' if count == 1 else 's'}"


def _dur(s: float) -> str:
    h, m = divmod(int(s) // 60, 60)
    if h and m:
        return f"{h}h {m:02d}m"
    return f"{h}h" if h else f"{m}m"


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
    for p in prompts:
        p.calls = [c for c in p.calls if c.ts >= cutoff]
    prompts = sorted((p for p in prompts if p.calls), key=lambda p: p.ts or 0)
    if not prompts:
        return [], []
    median = statistics.median(p.cost for p in prompts) or 1e-9
    windows: list[list[Prompt]] = []
    for p in prompts:
        if not windows or (p.ts or 0) - (windows[-1][0].ts or 0) > WINDOW_S:
            windows.append([])
        windows[-1].append(p)
    for w in windows:
        total = sum(p.cost for p in w) or 1e-9
        for p in w:
            p.window_share = p.cost / total
            p.times_median = p.cost / median
    for p in prompts:
        _explain(p)
    return sorted(prompts, key=lambda p: p.cost, reverse=True)[:top], prompts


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
        return f"[{code}m{s}[0m" if color else s

    full, empty = ("#", ".") if ascii_only else ("█", "░")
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
        calls = _n(len(p.calls), "model call")
        if subs:
            calls += f" ({subs} by subagents)"
        tag = _COLOR[p.cause]
        lines += [
            f"  {c('1', f'#{i}')}  {c('2', when)}  {c('34', label[p.project].ljust(pad))}"
            f"  {_clip(p.text, redact)}",
            f"      {c(tag, bar)} {c('1', f'{100 * p.window_share:.0f}%')} of that 5-hour window"
            f"  {c('2', '|')}  {p.times_median:,.0f}x your typical prompt",
            f"      {c(tag + ';1', p.cause)}  {p.detail[0]}",
        ]
        lines += [f"      {' ' * len(p.cause)}  {d}" for d in p.detail[1:]]
        lines += [
            f"      {c('2', f'{calls}, paid ${p.cost:,.2f}  ->  ')}{c('32', p.better)}",
            "",
        ]
    return lines
