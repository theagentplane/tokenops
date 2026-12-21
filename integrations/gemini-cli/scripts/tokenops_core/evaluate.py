"""What each saver saved or cost: ``saver-eval``. Run by hand; it never changes a setting.

Two sources, kept apart because they answer different questions:

* **A/B** (savers set to ``ab``): usage per prompt in sessions with the saver on against sessions with
  it off. It sees side effects, such as a trimmed result being read again, so it alone can say that a
  saver costs extra, and only it leads to advice. With fewer than ``MIN_SESSIONS`` sessions on each
  side the numbers are shown as an early look.
* **The action log**: how often each saver acted, and the tokens it cut from tool results.

Usage only: neither can see whether the work went as well.
"""

from __future__ import annotations

import random
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

from . import governor, modes, settings, surface

MIN_SESSIONS = 10
LOG_DAYS = 30


@dataclass
class Session:
    """What one session used."""

    cost: float
    tokens: int
    prompts: int
    calls: list = field(default_factory=list)  # ``calls.Call``, for ``diagnostics``


@dataclass
class Row:
    """One saver's A/B: sessions on each side and, with two or more on each, the difference."""

    on: int = 0
    off: int = 0
    change: float | None = None  # usage per prompt, on against off: -0.1 is 10% less
    low: float = 0.0
    high: float = 0.0
    usd: float = 0.0  # saved (positive) or added over the sessions that had it on
    tokens: int = 0

    @property
    def small(self) -> bool:
        return min(self.on, self.off) < MIN_SESSIONS

    @property
    def verdict(self) -> str:
        if self.change is None or self.small:
            return "early"
        return "costs" if self.low > 0 else "saves" if self.high < 0 else "unclear"


def used(calls: Iterable, prompts: int) -> Session | None:
    """Sum a session's model calls (``calls.Call``); None when it has no usage."""
    calls = list(calls)
    if not calls or prompts < 1:
        return None
    keys = (
        "input_tokens",
        "cache_creation_input_tokens",
        "cache_read_input_tokens",
        "output_tokens",
    )
    tokens = sum(int(c.usage.get(k) or 0) for c in calls for k in keys)
    cost = sum(governor.call_cost(c) for c in calls)
    return Session(cost, tokens, prompts, calls) if cost else None


def from_events(events: list) -> Session | None:
    """``used`` for an agent whose log reader gives ``sessions`` events."""
    from .sessions import prompts

    found = prompts(events, "", "", set())
    return used([c for p in found for c in p.calls], len(found))


def ratio_range(on: list[float], off: list[float], draws: int = 2000) -> tuple[float, float]:
    """95% bootstrap range of mean(on) / mean(off)."""
    rng = random.Random(0)
    ratios = []
    for _ in range(draws):
        a = [rng.choice(on) for _ in on]
        b = [rng.choice(off) for _ in off]
        ratios.append((sum(a) / len(a)) / (sum(b) / len(b)))
    ratios.sort()
    return ratios[int(0.025 * draws)], ratios[int(0.975 * draws) - 1]


def halves(session_usage: Callable[[str], Session | None]) -> dict[str, dict[bool, list[Session]]]:
    """Per saver, the sessions that drew it on (True) and off (False)."""
    groups: dict[str, dict[bool, list[Session]]] = {}
    for state in settings.all_sessions():
        arms = {k: v for k, v in (state.get("arms") or {}).items() if k in modes.SAVERS}
        if not arms:
            continue
        try:
            usage = session_usage(state.get("transcript_path") or "")
        except Exception:  # noqa: BLE001 - one unreadable log must not hide the others
            usage = None
        if usage is None:
            continue
        for name, on in arms.items():
            groups.setdefault(name, {True: [], False: []})[bool(on)].append(usage)
    return groups


def compare(session_usage: Callable[[str], Session | None]) -> dict[str, Row]:
    """Each saver's A/B, from every session that drew a half for it."""
    return {name: row(g[True], g[False]) for name, g in halves(session_usage).items()}


def row(with_it: list[Session], without: list[Session]) -> Row:
    """One saver's A/B, from its two halves."""
    r = Row(on=len(with_it), off=len(without))
    if min(r.on, r.off) < 2:
        return r
    on = [s.cost / s.prompts for s in with_it]
    off = [s.cost / s.prompts for s in without]
    mean_on, mean_off = sum(on) / len(on), sum(off) / len(off)
    r.change = mean_on / mean_off - 1
    low, high = ratio_range(on, off)
    r.low, r.high = low - 1, high - 1
    prompts = sum(s.prompts for s in with_it)
    r.usd = (mean_off - mean_on) * prompts
    each = [sum(s.tokens / s.prompts for s in g) / len(g) for g in (with_it, without)]
    r.tokens = round((each[1] - each[0]) * prompts)
    return r


def _saved(usd: float, tokens: int) -> str:
    def part(amount: float, text: str) -> str:
        return f"{text} {'saved' if amount >= 0 else 'added'}"

    return (
        f"about {part(usd, f'${abs(usd):.2f}')}, "
        f"{part(tokens, f'{abs(tokens):,} tokens')} in the sessions that had it on"
    )


def _measured(row: Row | None) -> list[str]:
    if row is None:
        return []
    if row.change is None:
        return [f"A/B: {row.on} sessions on, {row.off} off; too few to compare yet"]
    lines = [
        f"A/B: {100 * row.change:+.0f}% usage per prompt with it on "
        f"(95% range {100 * row.low:+.0f}% to {100 * row.high:+.0f}%), "
        f"{row.on} sessions on, {row.off} off",
        _saved(row.usd, row.tokens),
    ]
    if row.small:
        lines.append(
            f"Small sample: chance can explain this. Wait for {MIN_SESSIONS} on each side."
        )
    elif row.verdict == "unclear":
        lines.append("The range includes zero, so this may be chance.")
    return lines


def report(session_usage: Callable[[str], Session | None]) -> str:
    """The evaluation, per saver, and the command that turns off the ones that cost extra."""
    rows = compare(session_usage)
    acted = governor.recent_actions(LOG_DAYS)
    cut = governor.cut_by_policy(LOG_DAYS)
    s = surface.current()
    command = s.saver.rsplit(" ", 1)[0]
    lines = ["", "  What each saver saved or cost", ""]
    for name in modes.SAVERS:
        if modes.why_not(name):
            continue
        sdk = modes.SDK.get(name, name)
        found = _measured(rows.get(name))
        if acted.get(sdk):
            text = f"Acted {acted[sdk]}x in {LOG_DAYS} days"
            if sdk in cut:
                tokens, usd = cut[sdk]
                text += (
                    f", cutting {tokens:,} tokens (about ${usd:.2f} the first time they are read)"
                )
            found.append(text)
        if not found:
            found = ["No data yet"]
        lines.append(f"  {name} ({modes.mode(name)})")
        lines += [f"      {line}" for line in found]
    costs = [n for n, r in rows.items() if r.verdict == "costs" and modes.mode(n) != "off"]
    lines.append("")
    if costs:
        lines.append(
            f"  Cost you extra: {', '.join(costs)}. To turn off: {command} set {','.join(costs)} off"
        )
    else:
        lines.append(
            "  No saver has been shown to cost you extra, so there is nothing to turn off."
        )
    unmeasured = [
        n for n in modes.SAVERS if n not in modes.NO_AB and modes.mode(n) == "on" and n not in rows
    ]
    if unmeasured:
        lines.append(
            f"  Not measured: {', '.join(unmeasured)}. To measure one: {command} set <saver> ab"
        )
        lines.append(
            "  (it then runs in a random half of new sessions; only an A/B can show extra cost)"
        )
    lines.append("  Usage only, at API list prices: this cannot see whether the work went as well.")
    return "\n".join(lines)
