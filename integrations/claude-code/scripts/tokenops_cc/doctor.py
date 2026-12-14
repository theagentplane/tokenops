"""Why am I hitting my limit? One report: what cost the most, which prompts, and what to change.

Read from your own transcripts, nothing estimated from benchmarks:

* **The first message after a break.** Claude Code caches the conversation. Once the cache expires
  (1 hour on Claude plans, 5 minutes on an API key by default), the next call writes the whole
  conversation again, at 1.25x (5 min) or 2x (1 hour) the input price.
* **The most expensive prompts,** with every model call each one led to (``prompts``).
* **Re-reading context.** Every call reads the cached conversation again. Cheap per token, large
  in total for long sessions.
* **Output, and shell output.** What output-style tools (caveman) and shell-output tools (RTK)
  can shrink at most.

All of it comes from one pass over the transcripts (``prompts.find``), so the break share in the
headline and in "Where your usage goes" is the same number. Usage is priced at Anthropic API
list rates, so every row is comparable. On a Claude plan it is the share of your limit, not a
bill.
"""

from __future__ import annotations

import glob
import json
import os
import re
import textwrap
import time
from dataclasses import dataclass, field

from . import savers
from .cost import breakdown
from .prices import CACHE_WRITE_1H, CACHE_WRITE_5M, price_for, write_tokens
from .prompts import Call, Prompt, find, prompt_lines
from .transcript import Response

IDLE_COMPACTION = (2, 1, 299)  # Claude Code compacts idle sessions before the cache expires
LEAD_SHARE = 0.10  # breaks lead the report when they are at least this share of usage
RTK_CMD = re.compile(
    r"^\s*(git|ls|cat|head|tail|grep|rg|find|tree|wc|pytest|python3? -m pytest|npm|npx|pnpm|yarn|"
    r"bun|cargo|go (test|build)|tsc|eslint|jest|vitest|make|docker|kubectl|curl)\b"
)


@dataclass
class Diagnosis:
    days: int
    sessions: int
    cost: dict  # cost.breakdown() over all model calls
    rebuy_usd: float  # cache writes of the calls that came back to an expired cache
    rebuys: int
    worst_rebuy_usd: float
    saved_usd: float  # estimated saving had you run /compact before each of those breaks
    cache_writes_5m: int
    cache_writes_1h: int
    tool_chars: int
    rtk_chars: int
    version: tuple[int, ...] | None
    active_savers: list[str]
    top: list[Prompt] = field(default_factory=list)
    prompts: list[Prompt] = field(default_factory=list)


def _write_usd(call: Call) -> float:
    w5m, w1h = write_tokens(call.usage)
    return (w5m * CACHE_WRITE_5M + w1h * CACHE_WRITE_1H) * price_for(call.model)[0]["input"] / 1e6


def _scan_tools(path: str, seen: set[str]) -> tuple[int, int, tuple[int, ...] | None]:
    """Tool output chars, the part from RTK-compactable shell commands, newest Claude Code version.

    ``seen`` holds tool_use ids already counted in another file (forked sessions copy them).
    """
    bash: dict[str, str] = {}
    total = rtk = 0
    version = None
    with open(path, encoding="utf-8", errors="ignore") as f:
        for raw in f:
            try:
                o = json.loads(raw)
            except ValueError:
                continue
            m = re.match(r"(\d+)\.(\d+)\.(\d+)", o.get("version") or "")
            if m:
                version = max(version or (0,), tuple(int(x) for x in m.groups()))
            content = (o.get("message") or {}).get("content")
            for b in content if isinstance(content, list) else []:
                if not isinstance(b, dict):
                    continue
                if b.get("type") == "tool_use" and b.get("name") == "Bash":
                    bash[b.get("id", "")] = str((b.get("input") or {}).get("command", ""))
                elif b.get("type") == "tool_result":
                    tid = b.get("tool_use_id", "")
                    if tid in seen:
                        continue
                    seen.add(tid)
                    c = b.get("content")
                    n = (
                        len(c)
                        if isinstance(c, str)
                        else sum(len(x.get("text", "")) for x in c or [] if isinstance(x, dict))
                    )
                    total += n
                    if RTK_CMD.match(bash.get(b.get("tool_use_id", ""), "")):
                        rtk += n
    return total, rtk, version


def diagnose(projects_dir: str, days: int = 7, cwd: str | None = None, top: int = 3) -> Diagnosis:
    worst, prompts = find(projects_dir, days, top)
    calls = [c for p in prompts for c in p.calls]
    expired = [c for c in calls if c.expired]
    w5 = w1 = 0
    for c in calls:
        a, b = write_tokens(c.usage)
        w5 += a
        w1 += b
    cutoff = time.time() - days * 86400
    tool_chars = rtk_chars = 0
    version = None
    seen: set[str] = set()
    for path in sorted(glob.glob(os.path.join(projects_dir, "*", "*.jsonl")), key=os.path.getmtime):
        if os.path.getmtime(path) < cutoff:
            continue
        n, k, v = _scan_tools(path, seen)
        tool_chars += n
        rtk_chars += k
        if v and (version is None or v > version):
            version = v
    responses = [Response(c.model, c.usage, c.usage.get("speed"), c.sub) for c in calls]
    return Diagnosis(
        days=days,
        sessions=len({p.session for p in prompts}),
        cost=breakdown(responses),
        rebuy_usd=sum(_write_usd(c) for c in expired),
        rebuys=len(expired),
        worst_rebuy_usd=max((_write_usd(c) for c in expired), default=0.0),
        saved_usd=sum(c.cost - c.before for c in expired),
        cache_writes_5m=w5,
        cache_writes_1h=w1,
        tool_chars=tool_chars,
        rtk_chars=rtk_chars,
        version=version,
        active_savers=savers.detect(cwd),
        top=worst,
        prompts=prompts,
    )


STAR = "\u2b50"
STAR_ASCII = "*"
STAR_TEXT = "Saved you tokens? Star the repo: https://github.com/theagentplane/tokenops"


def share_line(d: Diagnosis) -> str:
    """One line a user can paste as is: their headline finding, no prompts, projects or dollars."""
    total = d.cost["cost_usd"] or 1e-9
    ask = "What's yours? uvx tokenops doctor"
    if d.rebuy_usd / total >= LEAD_SHARE:
        breaks = f"{100 * d.rebuy_usd / total:.0f}%"
        return f"{breaks} of my Claude Code usage went to the first message after a break. {ask}"
    if d.top:
        p = d.top[0]
        return (
            f"My most expensive Claude Code prompt cost {p.times_median:,.0f}x my typical one "
            f"({p.cause.lower()}). {ask}"
        )
    reads = f"{100 * d.cost['cost_cache_read'] / total:.0f}%"
    return f"{reads} of my Claude Code usage was re-reading the conversation. {ask}"


def render(
    d: Diagnosis,
    redact: bool = False,
    color: bool = False,
    ascii_only: bool = False,
    in_plugin: bool = True,
) -> str:
    c = d.cost
    total = c["cost_usd"]
    if total <= 0:
        return f"No Claude Code usage found in the last {d.days} days."

    def paint(code: str, s: str) -> str:
        return f"\033[{code}m{s}\033[0m" if color else s

    def pct(x: float) -> str:
        return f"{100 * x / total:.0f}%"

    old_version = bool(d.version and d.version < IDLE_COMPACTION)
    break_fix = (
        "Update Claude Code: v2.1.299+ compacts idle sessions before the cache expires."
        if old_version
        else f"/compact before you step away would have saved ~{pct(d.saved_usd)}."
    )
    out = [
        "",
        paint("1", "  Why am I hitting my limit?")
        + paint(
            "2",
            f"   (last {d.days} days, {d.sessions} sessions, {len(d.prompts):,} prompts, "
            f"${total:,.0f} at API list prices)",
        ),
        "",
    ]
    lead = d.rebuy_usd / total >= LEAD_SHARE
    if lead:
        out += [
            "  "
            + paint("1;31", pct(d.rebuy_usd))
            + paint("1", " of your Claude usage went to the first message after a break."),
            f"  {d.rebuys} times the cache had expired, so Claude reloaded the whole conversation.",
            "  " + paint("1;32", break_fix),
            "",
        ]
    if d.top:
        share = sum(p.cost for p in d.top) / total
        out += [
            paint(
                "1",
                "  Your most expensive prompt"
                if len(d.top) == 1
                else f"  Your {len(d.top)} most expensive prompts",
            )
            + paint("2", f"  ({pct(share * total)} of usage)"),
            "",
        ]
        out += prompt_lines(d.top, redact, color, ascii_only)

    growth = max(0.0, c["cost_cache_write"] - d.rebuy_usd)
    rows = [
        ("First message after a break (cache reloaded)", d.rebuy_usd),
        ("Re-reading context every call", c["cost_cache_read"]),
        ("Caching new context", growth),
        ("Claude's output", c["cost_output"]),
        ("Uncached input", c["cost_input"]),
    ]
    out.append(paint("1", "  Where your usage goes"))
    out += [f"    {pct(v):>4}  {name}" for name, v in sorted(rows, key=lambda x: -x[1])]
    sub = c["subagent_responses"]
    if sub:
        out.append(
            paint("2", f"          ({sub:,} of {c['responses']:,} model calls were subagents)")
        )

    fixes = []
    if not lead and d.rebuy_usd / total >= 0.05:  # when breaks lead, the headline says this
        fixes.append(
            f"Breaks cost you {pct(d.rebuy_usd)}: {d.rebuys} times the first message after a break found an expired "
            f"cache (worst: ${d.worst_rebuy_usd:.2f} for one call). {break_fix}"
        )
    if c["cost_cache_read"] / total >= 0.3:
        fixes.append(
            f"Re-reading is {pct(c['cost_cache_read'])}: every call reads the whole conversation "
            "again, so long sessions cost more per message. Use /clear when you switch to an "
            "unrelated task."
        )
    if d.cache_writes_5m > d.cache_writes_1h:
        fixes.append(
            "Your cache expires after 5 minutes (API-key default), so short pauses re-buy "
            'context too. Set "promptCacheTtl": "1h" in ~/.claude/settings.json.'
        )
    out_share = c["cost_output"] / total
    caveman = "caveman" in d.active_savers
    fixes.append(
        f"Output is {100 * out_share:.0f}% of your usage, so a terse-output tool like caveman can "
        f"save at most that{' (and about 8.5% of it in practice)' if out_share else ''}. "
        + (
            "Keep it for readability, not for your limit."
            if caveman and out_share < 0.2
            else "Not worth installing for your limit."
            if out_share < 0.2
            else "Worth a test."
        )
    )
    if d.tool_chars:
        share = d.rtk_chars / d.tool_chars
        rtk = "rtk" in d.active_savers
        fixes.append(
            f"{100 * share:.0f}% of the tool output Claude read came from shell commands RTK can "
            "compact (Read and Grep bypass it). "
            + (
                "Small: RTK can't move your limit much."
                if share < 0.2
                else "Large enough that RTK may help: test it."
                if not rtk
                else "RTK fits your work."
            )
        )
    out += ["", paint("1", "  What to change")]
    for i, f in enumerate(fixes, 1):
        out += textwrap.wrap(f, 98, initial_indent=f"    {i}. ", subsequent_indent="       ")
    warn = (
        ["  Warn me before the next one: /tokenops:saver on"]
        if in_plugin
        else [
            "  Warn me before the next one, in Claude Code:",
            "    /plugin marketplace add theagentplane/tokenops, then /tokenops:saver on",
        ]
    )
    out += ["", paint("1", "  Share yours"), "  " + share_line(d)]
    out += [
        "",
        paint(
            "2",
            "  Dollars are API list prices; on a Claude plan they are usage against your limit.",
        ),
        paint(
            "2",
            "  5-hour windows are estimated from your first prompt in each, not read from Anthropic.",
        ),
        *(paint("2", w) for w in warn),
        paint("2", f"  {STAR_ASCII if ascii_only else STAR} {STAR_TEXT}"),
        "",
    ]
    return "\n".join(out)
