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
* **Sessions, fixed overhead, round trips, compaction and the cache lifetime** (``checks``), and
  files read twice when the surface's reader counts them.

``focus`` narrows a diagnosis to one session (``--session``).

Usage is priced at API list rates, so every row is comparable. On a subscription plan it is the
share of your limit, not a bill. Where the agent's log records what each call was billed
(Copilot's AI credits), the report uses that instead, and says how much of the period it covers.
"""

from __future__ import annotations

import datetime as dt
import statistics
import textwrap
from dataclasses import dataclass, field

from . import card, checks, surface
from .calls import Prompt, _clip, _k, _n, prompt_lines, rebuy_usd, spend, usd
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
    sessions_by_cost: list[checks.SessionRow] = field(default_factory=list)
    overhead_usd: float = 0.0  # re-sending the system prompt, tools and memory files every call
    overhead_tokens: int = 0  # ... their size in the most expensive session
    round_trips: int = 0  # calls that added little but re-read a large context
    round_trip_usd: float = 0.0
    round_trip_ctx: int = 0  # their mean context
    compactions: list[checks.Compaction] = field(default_factory=list)
    lifetime: checks.CacheLifetime | None = None
    tool_calls: dict[str, int] = field(default_factory=dict)  # tool name: calls, if counted
    reread_files: int = 0  # file reads of a file already read in the session, unchanged since
    reread_chars: int = 0
    focus: checks.SessionRow | None = None  # the one session this report is about


def build(
    days: int,
    worst: list[Prompt],
    prompts: list[Prompt],
    tool_chars: int = 0,
    rtk_chars: int = 0,
    version: tuple[int, ...] | None = None,
    active_savers: list[str] | None = None,
    tool_calls: dict[str, int] | None = None,
    rereads: tuple[int, int] = (0, 0),
) -> Diagnosis:
    """``tool_calls`` (calls per tool name) and ``rereads`` (file reads of an unchanged file
    already read in that session, and their characters) are optional: pass them if the surface's
    reader counts them."""
    calls = [c for p in prompts for c in p.calls]
    expired = [c for c in calls if c.expired]
    w5 = w1 = 0
    for c in calls:
        a, b = write_tokens(c.usage)
        w5 += a
        w1 += b
    responses = [Response(c.model, c.usage, c.usage.get("speed"), c.sub) for c in calls]
    overhead_usd, overhead_tokens = checks.overhead(prompts)
    trips, trip_usd, trip_ctx = checks.round_trips(prompts)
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
        sessions_by_cost=checks.by_session(prompts),
        overhead_usd=overhead_usd,
        overhead_tokens=overhead_tokens,
        round_trips=trips,
        round_trip_usd=trip_usd,
        round_trip_ctx=trip_ctx,
        compactions=checks.compactions(prompts),
        lifetime=checks.cache_lifetime(prompts),
        tool_calls=dict(tool_calls or {}),
        reread_files=rereads[0],
        reread_chars=rereads[1],
    )


def focus(d: Diagnosis, key: str, top: int = 3) -> Diagnosis | None:
    """The same report for one session (``last``, or an id from the sessions table), or None.

    Tool output, tool calls and re-read files are counted over all sessions, so they are left out.
    """
    prompts = checks.pick(d.prompts, key)
    if not prompts:
        return None
    worst = sorted(prompts, key=lambda p: p.cost, reverse=True)[:top]
    one = build(d.days, worst, prompts, version=d.version, active_savers=d.active_savers)
    one.focus = one.sessions_by_cost[0]
    one.saved = d.saved
    return one


def session_lines(d: Diagnosis, redact: bool = False, color: bool = False) -> list[str]:
    """The most expensive sessions, with the id to see one on its own."""
    rows = d.sessions_by_cost
    if d.focus or len(rows) < 2:
        return []
    total = d.cost["cost_usd"] or 1e-9
    names: dict[str, str] = {}
    out = [_bold(color, "  Your most expensive sessions"), ""]
    for r in rows[:3]:
        names.setdefault(r.project, f"project {chr(65 + len(names) % 26)}")
        project = names[r.project] if redact else r.project[:18]
        when = dt.datetime.fromtimestamp(r.start).strftime("%a %H:%M")
        out.append(
            f"    {100 * r.cost / total:>3.0f}%  {usd(r.cost):>8}  {r.short}  {when}  {project}  "
            f"{_clip(r.first, redact, 30)}"
        )
        out.append(
            f"                         {_n(r.prompts, 'prompt')}, {_n(r.calls, 'model call')}, "
            f"context up to {_k(r.peak)}"
        )
    out += ["", f"  See one session: {surface.current().doctor} --session {rows[0].short}", ""]
    return out


def _bold(color: bool, text: str) -> str:
    return f"\033[1m{text}\033[0m" if color else text


def structure_fixes(d: Diagnosis) -> list[str]:
    """What the cross-call checks found, as fixes, largest first."""
    s = surface.current()
    total = d.cost["cost_usd"] or 1e-9
    found: list[tuple[float, str]] = []

    def pct(x: float) -> str:
        return f"{100 * x / total:.0f}%"

    if d.overhead_usd / total >= 0.15 and d.overhead_tokens:
        found.append(
            (
                d.overhead_usd,
                f"Fixed overhead is {pct(d.overhead_usd)}: every call sends ~"
                f"{_k(d.overhead_tokens)} tokens of system prompt, tool definitions and memory "
                f"files before your conversation, and {s.model} reads them again each time. "
                "Turn off MCP servers and tools you don't use in this project, and trim long "
                "memory files (CLAUDE.md, AGENTS.md).",
            )
        )
    if d.round_trip_usd / total >= 0.15 and d.round_trips >= 20:
        tools = sorted(d.tool_calls.items(), key=lambda x: -x[1])
        most = f" Most tool calls were {tools[0][0]} ({tools[0][1]:,})." if tools else ""
        found.append(
            (
                d.round_trip_usd,
                f"Small steps on a big context are {pct(d.round_trip_usd)}: {d.round_trips:,} "
                f"model calls each added under {_k(checks.ROUND_TRIP_NEW)} new tokens but re-read "
                f"~{_k(d.round_trip_ctx)}.{most} Ask for one script that does several steps, or "
                "hand exploring to a subagent, which starts from a small context.",
            )
        )
    kept = [c for c in d.compactions if c.after >= checks.KEPT]
    if kept:
        before = statistics.median(c.before for c in kept)
        after = statistics.median(c.after for c in kept)
        found.append(
            (
                total * 0.1,  # no dollar figure of its own: keep it after the measured ones
                f"Your sessions already compact ({len(d.compactions)} time"
                f"{'s' if len(d.compactions) != 1 else ''}), but context only fell from ~"
                f"{_k(round(before))} to ~{_k(round(after))}, so every later call still re-reads "
                f"that much. More {s.compact} won't help: start the next task with {s.clear} and "
                "a short note.",
            )
        )
    life = d.lifetime
    ttl = '"promptCacheTtl"' if s.slug == "claude-code" else ""
    if life and life.premium_1h / total >= 0.03 and life.premium_1h > life.saved_1h:
        how = (
            f'Set {ttl}: "5m" in ~/.claude/settings.json (idle compaction needs the hour).'
            if ttl
            else "Use a 5-minute cache if you can choose."
        )
        found.append(
            (
                life.premium_1h - life.saved_1h,
                f"1-hour cache writes cost 2x the input price, 5-minute ones 1.25x. The extra "
                f"was {pct(life.premium_1h)} of usage; the longer cache saved only "
                f"{pct(life.saved_1h)}, because your calls seldom paused 5 to 60 minutes. {how}",
            )
        )
    elif life and life.rewrites_5m / total >= 0.02 and life.rewrites_5m > life.premium_5m_to_1h:
        how = f'Set {ttl}: "1h" in ~/.claude/settings.json.' if ttl else "Use a 1-hour cache."
        found.append(
            (
                life.rewrites_5m - life.premium_5m_to_1h,
                f"Your cache expires after 5 minutes, and pauses of 5 to 60 minutes re-bought "
                f"context for {pct(life.rewrites_5m)} of usage, more than a 1-hour cache would "
                f"add ({pct(life.premium_5m_to_1h)}). {how}",
            )
        )
    if d.reread_files >= 5 and d.reread_chars >= 0.02 * max(d.tool_chars, 1):
        tokens = d.reread_chars // 4
        found.append(
            (
                total * 0.05,
                f"{d.reread_files:,} file reads re-read a file already in the context and "
                f"unchanged since (~{_k(tokens)} tokens). Each copy stays in the conversation and "
                "is re-read on every later call. Ask it to use what it already read, or read "
                "only the lines it needs.",
            )
        )
    return [text for _, text in sorted(found, key=lambda x: -x[0])]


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
    scope = (
        f"session {d.focus.short} from "
        f"{dt.datetime.fromtimestamp(d.focus.start).strftime('%a %H:%M')}"
        if d.focus
        else f"last {d.days} days, {d.sessions} sessions"
    )
    unit, rate = s.credit
    billed = c.get("billed_usd", 0.0) if unit else 0.0
    if billed and billed >= 0.995 * total:
        priced = f"{spend(total)} as {s.model} billed it"
    elif billed:
        priced = f"{spend(total)}, {pct(total - billed)} of it at API list prices"
    else:
        priced = f"${total:,.{0 if total >= 10 else 2}f} at API list prices"
    out = [
        "",
        paint("1", "  Why am I hitting my limit?")
        + paint("2", f"   ({scope}, {_n(len(d.prompts), 'prompt')}, {priced})"),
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
    out += session_lines(d, redact, color)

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
    fixes += structure_fixes(d)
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
    notes = [s.plan_note] if s.plan_note and not billed else []
    if billed:
        rest = (
            f" Calls the log has no {unit} for ({c['responses'] - c['billed_responses']:,} of"
            f" {c['responses']:,}) are priced at API list prices."
            if c["billed_responses"] < c["responses"]
            else ""
        )
        notes.append(
            f"{unit[0].upper()}{unit[1:]} are what {s.model} recorded for each call, at"
            f" ${rate:g} each.{rest}"
        )
    notes.append(
        f"  {s.window[0].upper()}{s.window[1:]}s are estimated from your first prompt in each, "
        f"not read from {s.provider}."
    )
    if not d.focus:  # the share line speaks for the whole period, not one session
        out += ["", paint("1", "  Share yours"), "  " + share_line(d)]
    out += ["", *(paint("2", n if n.startswith("  ") else f"  {n}") for n in notes)]
    out += [*(paint("2", w) for w in warn), ""]
    return "\n".join(out)
