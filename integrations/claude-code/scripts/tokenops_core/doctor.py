"""Why am I hitting my limit? One report: what cost the most, which prompts, and what to change.

A surface reads its own logs into prompts (``calls.Prompt``) and counts tool output; ``build``
turns that into a ``Diagnosis`` and ``render`` into the report. Nothing is estimated from
benchmarks:

* **The first message after a break.** Providers cache the conversation. Once the cache expires,
  the next call pays for the whole conversation again (a cache write, or uncached input).
* **The most expensive prompts,** with every model call each one led to.
* **Re-reading context.** Every call reads the cached conversation again. Cheap per token, large
  in total for long sessions.
* **Output, and shell output.** What output-style tools (caveman) and shell-output tools (RTK)
  can shrink at most.

Usage is priced at API list rates, so every row is comparable. On a subscription plan it is the
share of your limit, not a bill.
"""

from __future__ import annotations

import textwrap
from dataclasses import dataclass, field

from . import card, surface
from .calls import Prompt, prompt_lines, rebuy_usd
from .cost import breakdown
from .prices import write_tokens
from .usage import Response

LEAD_SHARE = 0.10  # breaks lead the report when they are at least this share of usage


@dataclass
class Diagnosis:
    days: int
    sessions: int
    cost: dict  # cost.breakdown() over all model calls
    rebuy_usd: float  # what the calls that came back to an expired cache paid for it
    rebuys: int
    worst_rebuy_usd: float
    saved_usd: float  # estimated saving had you compacted before each of those breaks
    cache_writes_5m: int
    cache_writes_1h: int
    tool_chars: int
    rtk_chars: int
    version: tuple[int, ...] | None
    active_savers: list[str]
    top: list[Prompt] = field(default_factory=list)
    prompts: list[Prompt] = field(default_factory=list)
    saved: dict = field(default_factory=dict)  # governor.saved(): what saver mode kept out


def build(
    days: int,
    worst: list[Prompt],
    prompts: list[Prompt],
    tool_chars: int = 0,
    rtk_chars: int = 0,
    version: tuple[int, ...] | None = None,
    active_savers: list[str] | None = None,
) -> Diagnosis:
    calls = [c for p in prompts for c in p.calls]
    expired = [c for c in calls if c.expired]
    w5 = w1 = 0
    for c in calls:
        a, b = write_tokens(c.usage)
        w5 += a
        w1 += b
    responses = [Response(c.model, c.usage, c.usage.get("speed"), c.sub) for c in calls]
    return Diagnosis(
        days=days,
        sessions=len({p.session for p in prompts}),
        cost=breakdown(responses),
        rebuy_usd=sum(rebuy_usd(c) for c in expired),
        rebuys=len(expired),
        worst_rebuy_usd=max((rebuy_usd(c) for c in expired), default=0.0),
        saved_usd=sum(c.cost - c.before for c in expired),
        cache_writes_5m=w5,
        cache_writes_1h=w1,
        tool_chars=tool_chars,
        rtk_chars=rtk_chars,
        version=version,
        active_savers=active_savers or [],
        top=worst,
        prompts=prompts,
    )


def share_line(d: Diagnosis) -> str:
    """One line a user can paste as is, with no prompts, projects or paths: what saver mode saved
    when that is at least a cent, else the headline finding without dollars."""
    s = surface.current()
    if card.has_saving(d):
        return f"{card.headline(d)} {card.top_cause(d)} {card.URL}"
    total = d.cost["cost_usd"] or 1e-9
    ask = f"What's yours? {s.share}"
    if d.rebuy_usd / total >= LEAD_SHARE:
        breaks = f"{100 * d.rebuy_usd / total:.0f}%"
        return f"{breaks} of my {s.name} usage went to the first message after a break. {ask}"
    if d.top:
        p = d.top[0]
        return (
            f"My most expensive {s.name} prompt cost {p.times_median:,.0f}x my typical one "
            f"({p.cause.lower()}). {ask}"
        )
    reads = f"{100 * d.cost['cost_cache_read'] / total:.0f}%"
    return f"{reads} of my {s.name} usage was re-reading the conversation. {ask}"


def render(
    d: Diagnosis,
    redact: bool = False,
    color: bool = False,
    ascii_only: bool = False,
    in_plugin: bool = True,
) -> str:
    s = surface.current()
    c = d.cost
    total = c["cost_usd"]
    if total <= 0:
        return f"No {s.name} usage found in the last {d.days} days."

    def paint(code: str, text: str) -> str:
        return f"\033[{code}m{text}\033[0m" if color else text

    def pct(x: float) -> str:
        return f"{100 * x / total:.0f}%"

    old_version = bool(s.idle_compaction and d.version and d.version < s.idle_compaction)
    version = ".".join(map(str, s.idle_compaction or ()))
    break_fix = (
        f"Update {s.name}: v{version}+ compacts idle sessions before the cache expires."
        if old_version
        else f"{s.compact} before you step away would have saved ~{pct(d.saved_usd)}."
        if d.saved_usd / total >= 0.01  # compacting a small conversation costs more than it saves
        else f"{s.clear} with a short note after a break re-sends far less."
    )
    out = [
        "",
        paint("1", "  Why am I hitting my limit?")
        + paint(
            "2",
            f"   (last {d.days} days, {d.sessions} sessions, {len(d.prompts):,} prompts, "
            f"${total:,.{0 if total >= 10 else 2}f} at API list prices)",
        ),
        "",
    ]
    lead = d.rebuy_usd / total >= LEAD_SHARE
    if lead:
        out += [
            "  "
            + paint("1;31", pct(d.rebuy_usd))
            + paint("1", f" of your {s.model} usage went to the first message after a break."),
            f"  {d.rebuys} time{'s' if d.rebuys != 1 else ''} the cache had expired, so {s.model} reloaded the whole"
            " conversation.",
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

    if s.cache_writes:
        growth = max(0.0, c["cost_cache_write"] - d.rebuy_usd)
        rows = [
            ("First message after a break (cache reloaded)", d.rebuy_usd),
            ("Re-reading context every call", c["cost_cache_read"]),
            ("Caching new context", growth),
            (f"{s.model}'s output", c["cost_output"]),
            ("Uncached input", c["cost_input"]),
        ]
    else:
        fresh = max(0.0, c["cost_input"] + c["cost_cache_write"] - d.rebuy_usd)
        rows = [
            ("First message after a break (cache expired)", d.rebuy_usd),
            ("Re-reading context every call", c["cost_cache_read"]),
            ("New input (not cached yet)", fresh),
            (f"{s.model}'s output", c["cost_output"]),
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
            f"Breaks cost you {pct(d.rebuy_usd)}: {d.rebuys} times the first message after a "
            f"break found an expired cache (worst: ${d.worst_rebuy_usd:.2f} for one call). "
            f"{break_fix}"
        )
    if c["cost_cache_read"] / total >= 0.3:
        fixes.append(
            f"Re-reading is {pct(c['cost_cache_read'])}: every call reads the whole conversation "
            f"again, so long sessions cost more per message. Use {s.clear} when you switch to an "
            "unrelated task."
        )
    if s.slug == "claude-code" and d.cache_writes_5m > d.cache_writes_1h:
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
            f"{100 * share:.0f}% of the tool output {s.model} read came from shell commands RTK "
            "can compact (file reads and searches bypass it). "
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
    warn = [f"  Warn me before the next one: {s.saver}"] if in_plugin else list(s.install)
    notes = [s.plan_note] if s.plan_note else []
    notes.append(
        f"  {s.window[0].upper()}{s.window[1:]}s are estimated from your first prompt in each, "
        f"not read from {s.provider}."
    )
    out += ["", paint("1", "  Share yours"), "  " + share_line(d)]
    out += ["", *(paint("2", n if n.startswith("  ") else f"  {n}") for n in notes)]
    out += [*(paint("2", w) for w in warn), ""]
    return "\n".join(out)
