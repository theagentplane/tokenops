"""Saver A/B: turn each saver on in a random half of sessions and keep it only if it saves.

At session start, every saver that can be tested (caveman, smart RTK) is switched on or off at
random and the choice is stored with the session (``pick``). Comparing usage per prompt between
the two halves, after at least ``MIN_SESSIONS`` sessions in each, gives the saver's measured
effect on this user's own work. A saver is kept on when the whole 95% range is a saving, turned
off when it cannot save 5% or more, and tested further otherwise. Hooks cannot see task quality,
so this measures usage only.
"""

from __future__ import annotations

import random
from collections.abc import Callable

from . import settings

MIN_SESSIONS = 10
SAVERS = ("caveman", "rtk")
NAMES = {"caveman": "caveman", "rtk": "Smart RTK"}


def pick(session_id: str, testable: dict[str, bool], log_path: str = "") -> dict[str, bool]:
    """This session's arms, chosen once (kept on resume and compaction)."""
    config = settings.load_config()
    sid = session_id or "unknown"
    state = settings.load_session(sid)
    if "arms" not in state:
        decided = config.get("decisions", {})
        state["arms"] = {
            saver: decided[saver] == "on" if saver in decided else random.random() < 0.5
            for saver, ok in testable.items()
            if ok
        }
        state["transcript_path"] = log_path
        settings.save_session(sid, state)
    return state["arms"]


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


def results(usage_per_prompt: Callable[[str], float | None]) -> dict[str, dict]:
    """Per saver: sessions on and off, measured change and verdict. Saves decisions to config."""
    groups: dict[str, dict[bool, list[float]]] = {s: {True: [], False: []} for s in SAVERS}
    for state in settings.all_sessions():
        if not state.get("arms"):
            continue
        value = usage_per_prompt(state.get("transcript_path", ""))
        if not value:
            continue
        for saver, on in state["arms"].items():
            groups[saver][on].append(value)
    config = settings.load_config()
    before = dict(config.get("decisions", {}))
    out: dict[str, dict] = {}
    for saver, g in groups.items():
        on, off = g[True], g[False]
        if not on and not off:
            continue
        row: dict = {"on": len(on), "off": len(off), "verdict": "testing"}
        if min(len(on), len(off)) >= MIN_SESSIONS:
            ratio = (sum(on) / len(on)) / (sum(off) / len(off))
            lo, hi = ratio_range(on, off)
            row.update(change=ratio - 1, low=lo - 1, high=hi - 1)
            if hi < 1:
                row["verdict"] = "on"
            elif lo > 0.95:
                row["verdict"] = "off"
            if row["verdict"] != "testing":
                config.setdefault("decisions", {})[saver] = row["verdict"]
        out[saver] = row
    if config.get("decisions", {}) != before:
        try:
            settings.save_config(config)
        except OSError:  # a read-only sandbox (Codex): the report still prints
            pass
    return out


def render(rows: dict[str, dict]) -> str:
    if not rows:
        return ""
    lines = ["", "Measured on your sessions (saver mode A/B, usage per prompt)"]
    for saver, r in rows.items():
        if "change" not in r:
            lines.append(
                f"  {NAMES[saver]:10s} testing: {r['on']} sessions on, {r['off']} off "
                f"(decides at {MIN_SESSIONS} each)"
            )
            continue
        verdict = {"on": "kept on", "off": "turned off", "testing": "still testing"}[r["verdict"]]
        lines.append(
            f"  {NAMES[saver]:10s} {100 * r['change']:+.0f}% usage per prompt "
            f"(95% range {100 * r['low']:+.0f}% to {100 * r['high']:+.0f}%) -> {verdict}"
        )
    lines.append("  Usage only: hooks cannot see whether the work went as well.")
    return "\n".join(lines)
