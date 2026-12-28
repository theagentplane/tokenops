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
import os
import statistics
from dataclasses import dataclass, field

from . import card, checks, layout, mcp_auto, modes, overhead, surface
from .calls import Prompt, _k, _n, rebuy_usd, spend
from .cost import breakdown
from .prices import write_tokens
from .usage import Response

BIG_START = 15_000  # tokens a session starts at, from which MCP tool definitions are worth a look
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
    start: list[tuple[str, int]] = field(default_factory=list)  # overhead.parts(): what it is
    unused: list[overhead.Unused] = field(default_factory=list)  # loaded, never called
    skills_listed: int = 0  # skills listed in a session, median
    unused_config: list[str] = field(default_factory=list)  # set up, never called (no sizes)
    unused_files: dict[str, str] = field(default_factory=dict)  # ... and the file that sets each up
    failing: list[tuple[str, str]] = field(
        default_factory=list
    )  # MCP servers that never start: why
    mcp_tools: dict[str, dict[str, int]] = field(default_factory=dict)  # server: {tool: calls}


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
    starts: list[overhead.Start] | None = None,
    called: tuple[set[str], set[str]] = (set(), set()),
    logs: list[str] | None = None,
    cwd: str | None = None,
) -> Diagnosis:
    """``tool_calls`` (calls per tool name) and ``rereads`` (file reads of an unchanged file
    already read in that session, and their characters) are optional: pass them if the surface's
    reader counts them.

    ``starts`` (what each session loaded) and ``called`` (MCP servers and skills used) come from
    readers whose log records the start (``overhead``). Other readers pass their ``logs``: the
    MCP servers in the surface's config files (``cwd`` for the project's) that no log calls."""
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
    starts = starts or []
    s = surface.current()
    here = cwd or os.getcwd()
    unused_config: list[str] = []
    servers: dict[str, str] = {}
    if logs is not None and s.mcp_files:
        servers = overhead.configured(s.mcp_files, cwd)
        unused_config = [
            name
            for name in overhead.never_called(servers, logs, s.mcp_any)
            if not mcp_auto.left_out(name, servers[name], (), here)
        ]
    d = Diagnosis(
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
        start=overhead.parts(starts),
        unused=[
            u
            for u in overhead.unused(starts, prompts, *called)
            if u.kind != "server" or not mcp_auto.left_out(u.name, "", u.aliases, here)
        ],
        skills_listed=round(statistics.median(len(x.skills) for x in starts)) if starts else 0,
        unused_config=unused_config,
        unused_files={name: servers[name] for name in unused_config},
        failing=[(f.name, f.why) for f in mcp_auto.failing(here)] if starts else [],
        mcp_tools=overhead.by_server(tool_calls or {})
        or overhead.mcp_calls(list(servers), logs or []),
    )
    return d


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


def structure_fixes(d: Diagnosis) -> list[str]:
    """What the cross-call checks found, as fixes, largest first."""
    s = surface.current()
    total = d.cost["cost_usd"] or 1e-9
    found: list[tuple[float, str]] = []

    def pct(x: float) -> str:
        return f"{100 * x / total:.0f}%"

    if d.overhead_usd / total >= 0.15 and d.overhead_tokens:
        found.append((d.overhead_usd, _overhead_text(d, pct(d.overhead_usd))))
    found += _unused_fixes(d, total)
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


def _names(names: list[str], most: int = 4) -> str:
    """``a, b, c and 2 more``."""
    shown = names[:most]
    rest = len(names) - len(shown)
    if rest:
        return f"{', '.join(shown)} and {rest} more"
    return shown[0] if len(shown) == 1 else f"{', '.join(shown[:-1])} and {shown[-1]}"


def _shown(name: str) -> str:
    """A server's name as the agent shows it; an id-only name is a connector's."""
    if overhead.ID.fullmatch(name):
        return f"a connector ({name[:8]})"
    return name


def _overhead_text(d: Diagnosis, share: str) -> str:
    s = surface.current()
    head = (
        f"Fixed overhead is {share}: every call sends ~{_k(d.overhead_tokens)} tokens of system "
        f"prompt, tool definitions and memory files before your conversation, and {s.model} "
        "reads them again each time."
    )
    if not d.start:
        return (
            f"{head} Turn off MCP servers and tools you don't use in this project, and trim long "
            "memory files (CLAUDE.md, AGENTS.md)."
        )
    known = sum(t for _, t in d.start)
    parts = [f"{label} ~{_tok(t)}" for label, t in d.start if t >= 100]
    rest = d.overhead_tokens - known
    if rest > 0:
        parts.append(f"built-in tool definitions, memory files and the rest ~{_tok(rest)}")
    return f"{head} In a typical session it is: {'; '.join(parts)}."


def _tok(tokens: int) -> str:
    """``500``, ``1.5k``, ``12k``: small parts keep a digit that ``_k`` would round away."""
    if tokens < 1000:
        return f"{tokens:,}"
    if tokens < 10_000:
        return f"{tokens / 1000:.1f}".rstrip("0").rstrip(".") + "k"
    return f"{tokens / 1000:,.0f}k"


def _switch_hint() -> str:
    """Where TokenOps can switch servers off itself (the ``mcp`` saver): how to let it."""
    if modes.why_not("mcp") or not surface.current().mcp_switch:
        return ""
    if mcp_auto.is_on():
        return " The mcp saver is on, so TokenOps does it for you at the start of a session."
    command = surface.current().saver.rsplit(" ", 1)[0]
    return f" Or let TokenOps do it for you: {command} set mcp on (undo any with {command} mcp restore)."


def _skills_hint() -> str:
    """The ``skills`` saver, where it exists and is off."""
    if modes.why_not("skills"):
        return ""
    if modes.mode("skills") == "on":
        return " The skills saver is on: it lists the ones it can reach by name only."
    command = surface.current().saver.rsplit(" ", 1)[0]
    return f" Or list them by name only, still usable: {command} set skills on."


def _unused_fixes(d: Diagnosis, total: float) -> list[tuple[float, str]]:
    """Fixes for MCP servers and skills you pay for and never use, weighted by their cost."""
    s = surface.current()
    out: list[tuple[float, str]] = []
    days = f"{d.days} day{'s' if d.days != 1 else ''}"
    if d.failing:
        n = len(d.failing)
        each = "; ".join(f"{_shown(name)} ({why})" for name, why in d.failing[:4])
        more = f" and {n - 4} more" if n > 4 else ""
        out.append(
            (
                total * 0.02,  # no size in the log: after the measured findings
                f"{_n(n, 'MCP server')} never start{'s' if n == 1 else ''}: {each}{more}. "
                f"Fix the server, or turn it off: {s.mcp_off.format(name=d.failing[0][0])}."
                f"{_switch_hint()}",
            )
        )
    if d.mcp_tools and not s.mcp_deferred and d.overhead_tokens >= BIG_START:
        used = "; ".join(f"{n}: {overhead.tool_counts(c)}" for n, c in d.mcp_tools.items())
        how = (
            f"Keep only the tools you use with {s.mcp_keep} for the server.{_switch_hint()}"
            if s.mcp_keep
            else "Turn off a server in the projects that do not need it."
        )
        out.append(
            (
                total * 0.02,
                f"{s.name} sends every tool definition of each MCP server with every call, and your "
                f"sessions start at up to ~{_k(d.overhead_tokens)} tokens. The MCP tools you called in "
                f"{days}: {used}. {how}",
            )
        )
    servers = [u for u in d.unused if u.kind == "server"]
    if servers:
        n, per_call = len(servers), sum(u.tokens for u in servers)
        usd = sum(u.usd for u in servers)
        names = _names([f"{_shown(u.name)} (~{_tok(u.tokens)})" for u in servers])
        out.append(
            (
                usd,
                f"{_n(n, 'MCP server')} loaded but never called in {days}: {names}. "
                f"In the sessions that load {'them' if n > 1 else 'it'}, "
                f"{'they add' if n > 1 else 'it adds'} up to ~{_tok(per_call)} tokens to every call "
                f"({spend(usd)}, {100 * usd / total:.1f}% of usage). To turn {'one' if n > 1 else 'it'} off, "
                f"{s.mcp_off.format(name=servers[0].name)}.{_switch_hint()}",
            )
        )
    skills = [u for u in d.unused if u.kind == "skill"]
    if skills:
        per_call, usd = sum(u.tokens for u in skills), sum(u.usd for u in skills)
        listed = f" of the {d.skills_listed} listed" if d.skills_listed > len(skills) else ""
        out.append(
            (
                usd,
                f"{_n(len(skills), 'skill')}{listed} never used in {days}: "
                f"{_names([u.name for u in skills])}. "
                f"In the sessions that list {'them' if len(skills) > 1 else 'it'}, "
                f"{'their descriptions add' if len(skills) > 1 else 'its description adds'} up to "
                f"~{_tok(per_call)} "
                f"tokens to every call ({spend(usd)}, {100 * usd / total:.1f}% of usage). Turn "
                f"off plugins you don't use (/plugin), and remove skills you don't need.{_skills_hint()}",
            )
        )
    if d.unused_config:
        n = len(d.unused_config)
        cost = (
            f"{s.name} sends their tool names with every call."
            if s.mcp_deferred
            else f"{s.name} sends every tool definition of {'each' if n > 1 else 'it'} with "
            "every call."
        )
        off = s.mcp_off.format(name=d.unused_config[0])
        how = f" To turn {'one' if n > 1 else 'it'} off, {off}." if off else ""
        how += _switch_hint()
        out.append(
            (
                total * 0.02,  # no size in the log: after the measured findings
                f"{_n(n, 'MCP server')} set up but never called in {days}: "
                f"{_names(d.unused_config)}. {cost}{how}",
            )
        )
    return out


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
    fmt: str = "text",
    width: int = 88,
) -> str:
    """The report: ``fmt`` "text" for a terminal (with ANSI colour if ``color``), "markdown" for
    an agent's chat panel. ``layout`` writes both from the same ``Report``."""
    r = report(d, redact, in_plugin)
    if r is None:
        return f"No {surface.current().name} usage found in the last {d.days} days."
    if fmt == "markdown":
        return layout.markdown(r)
    if fmt == "plain":
        return layout.plain(r, ascii_only)
    return layout.text(r, color, ascii_only, width)


def report(d: Diagnosis, redact: bool = False, in_plugin: bool = True) -> layout.Report | None:
    """What the report says, in the order it says it, or None when there is no usage."""
    s = surface.current()
    c = d.cost
    total = c["cost_usd"]
    if total <= 0:
        return None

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
        else f"last {d.days} days, {_n(d.sessions, 'session')}"
    )
    unit, rate = s.credit
    billed = c.get("billed_usd", 0.0) if unit else 0.0
    if billed and billed >= 0.995 * total:
        priced = f"{spend(total)} as {s.model} billed it"
        figure = layout.Figure("Usage", spend(total), f"as {s.model} billed it")
    elif billed:
        priced = f"{spend(total)}, {pct(total - billed)} of it at API list prices"
        figure = layout.Figure("Usage", spend(total), f"{pct(total - billed)} at API list prices")
    else:
        money = f"${total:,.{0 if total >= 10 else 2}f}"
        priced = f"{money} at API list prices"
        figure = layout.Figure("Usage", money, "at API list prices")
    scope += f", {_n(len(d.prompts), 'prompt')}, {priced}"

    if s.cache_writes:
        growth = max(0.0, c["cost_cache_write"] - d.rebuy_usd)
        rows = [
            ("First message after a break (cache reloaded)", d.rebuy_usd, "breaks"),
            ("Re-reading context every call", c["cost_cache_read"], "re-reading"),
            ("Caching new context", growth, "new context"),
            (f"{s.model}'s output", c["cost_output"], "output"),
            ("Uncached input", c["cost_input"], "uncached input"),
        ]
    else:
        fresh = max(0.0, c["cost_input"] + c["cost_cache_write"] - d.rebuy_usd)
        rows = [
            ("First message after a break (cache expired)", d.rebuy_usd, "breaks"),
            ("Re-reading context every call", c["cost_cache_read"], "re-reading"),
            ("New input (not cached yet)", fresh, "new input"),
            (f"{s.model}'s output", c["cost_output"], "output"),
        ]
    rows.sort(key=lambda x: -x[1])
    _, big, short = rows[0]
    second = f"then {pct(rows[1][1])} {rows[1][2]}" if len(rows) > 1 and rows[1][1] else ""
    figures = [figure, layout.Figure("Biggest cause", f"{pct(big)} {short}", second,
                                     layout.level(big / total))]  # fmt: skip
    if d.top:
        p = d.top[0]
        times = f"{p.times_median:,.0f}x your typical prompt"
        figures.append(layout.Figure("Most expensive prompt", spend(p.cost), times))

    # "your Claude usage"; a surface whose model is generic ("your model") goes by its own name
    yours = f"your {s.model if s.model[:1].isupper() else s.name} usage"
    lead = d.rebuy_usd / total >= LEAD_SHARE
    fixes: list[layout.Fix] = []
    if lead:
        headline = f"{pct(d.rebuy_usd)} of {yours} went to the first message after a break."
        more = (
            f"{d.rebuys} time{'s' if d.rebuys != 1 else ''} the cache had expired, so {s.model} "
            "reloaded the whole conversation."
        )
        fixes.append(layout.Fix(break_fix, layout.level(d.rebuy_usd / total)))
        level = layout.level(d.rebuy_usd / total)
    else:
        what = {
            "re-reading": "re-reading the conversation on every call",
            "new context": "caching new context",
            "new input": "new input it had not cached yet",
            "output": f"{s.model}'s output",
            "uncached input": "uncached input",
            "breaks": "the first message after a break",
        }[short]
        headline = f"{pct(big)} of {yours} went to {what}."
        more = ""
        level = layout.level(big / total)
    if not lead and d.rebuy_usd / total >= 0.05:  # when breaks lead, the headline says this
        fixes.append(
            layout.Fix(
                f"Breaks cost you {pct(d.rebuy_usd)}: {d.rebuys} times the first message after a "
                f"break found an expired cache (worst: ${d.worst_rebuy_usd:.2f} for one call). "
                f"{break_fix}",
                layout.level(d.rebuy_usd / total),
            )
        )
    if c["cost_cache_read"] / total >= 0.3:
        fixes.append(
            layout.Fix(
                f"Re-reading is {pct(c['cost_cache_read'])}: every call reads the whole "
                "conversation again, so long sessions cost more per message. Use "
                f"{s.clear} when you switch to an unrelated task.",
                layout.level(c["cost_cache_read"] / total),
            )
        )
    # unused servers and skills weigh what they cost; the other checks keep their own weight
    small = {t: layout.level(usd / total) for usd, t in _unused_fixes(d, total)}
    fixes += [layout.Fix(t, small.get(t, layout.MID)) for t in structure_fixes(d)]
    out_share = c["cost_output"] / total
    caveman = "caveman" in d.active_savers
    fixes.append(
        layout.Fix(
            f"Output is {100 * out_share:.0f}% of your usage, so a terse-output tool like caveman "
            f"can save at most that{' (and about 8.5% of it in practice)' if out_share else ''}. "
            + (
                "Keep it for readability, not for your limit."
                if caveman and out_share < 0.2
                else "Not worth installing for your limit."
                if out_share < 0.2
                else "Worth a test."
            ),
            layout.LOW if out_share < 0.2 else layout.MID,
        )
    )
    if d.tool_chars:
        share = d.rtk_chars / d.tool_chars
        rtk = "rtk" in d.active_savers
        fixes.append(
            layout.Fix(
                f"{100 * share:.0f}% of the tool output {s.model} read came from shell commands "
                "RTK can compact (file reads and searches bypass it). "
                + (
                    "Small: RTK can't move your limit much."
                    if share < 0.2
                    else "Large enough that RTK may help: test it."
                    if not rtk
                    else "RTK fits your work."
                ),
                layout.LOW if share < 0.2 or rtk else layout.MID,
            )
        )

    if all(f.level == layout.LOW for f in fixes) and big / total >= 0.3:
        # the headline names a large cause that no check above has advice for: give its own
        advice = {
            "new context": "big files and tool output entering the context. Ask it to read only "
            "the lines it needs (head, grep) and keep command output short.",
            "new input": "big files and tool output entering the context. Ask it to read only "
            "the lines it needs (head, grep) and keep command output short.",
            "uncached input": "input sent without the cache. Keep long sessions going rather than "
            "restarting them, so the conversation is read from the cache.",
            "output": f"{s.model}'s replies. Ask for shorter answers, or test a terse-output tool "
            "like caveman.",
            "re-reading": f"re-reading the conversation. Use {s.clear} when you switch to an "
            "unrelated task.",
        }.get(short)
        if advice:
            fixes.insert(0, layout.Fix(f"{pct(big)} is {advice}", layout.level(big / total)))
    # "Do this first" is the weightiest finding; findings of equal weight keep their order
    rank = {layout.HIGH: 0, layout.MID: 1, layout.LOW: 2}
    fixes.sort(key=lambda f: rank[f.level])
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
    sub = c["subagent_responses"]
    from . import diagnostics  # late: diagnostics builds on this module

    return layout.Report(
        scope=scope,
        headline=headline,
        headline_level=level,
        headline_more=more,
        figures=figures,
        fixes=fixes,
        prompts=d.top,
        prompts_share=sum(p.cost for p in d.top) / total,
        sessions=[] if d.focus else d.sessions_by_cost,
        total=total,
        usage=[(name, v / total) for name, v, _ in rows],
        usage_note=f"({sub:,} of {c['responses']:,} model calls were subagents)" if sub else "",
        share="" if d.focus else share_line(d),  # the share line speaks for the whole period
        warn=warn,
        notes=notes,
        issue=layout.issue_url(diagnostics.version()),
        redact=redact,
    )
