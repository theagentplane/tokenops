"""The command line every plugin shares: doctor, saver and prices.

tokenops [doctor] [--days N] [--redact]    Why am I hitting my limit? (doctor is the default)
tokenops doctor --card [FILE.svg]          Also write a picture of the summary, to share
tokenops saver [on|off|status]             Saver mode
tokenops saver cap <dollars> [day|session] | cap off      Hold the next prompt at a spend cap
tokenops saver trim <tokens> | trim off     Trim tool results over this size (default 8000)
tokenops saver policy <name> on|off        Turn one of the SDK's policies on or off
tokenops prices [status|refresh|auto on|auto off]

A plugin passes what differs: how to diagnose its logs, its saver status lines, and the A/B
report.
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Callable

from . import card, pricebook, settings
from .doctor import Diagnosis, render


def _set(words: list[str], config: dict) -> str:
    """Set ``cap``, ``trim`` or ``policy`` in ``config``: '' when done, else what is wrong."""
    from . import governor

    if words[0] == "cap" and len(words) >= 2:
        if words[1] == "off":
            config.pop("cap", None)
            return ""
        try:
            usd = float(words[1].lstrip("$"))
        except ValueError:
            return f"Not a dollar amount: {words[1]}"
        per = words[2] if len(words) > 2 else "session"
        if usd <= 0 or per not in ("day", "session"):
            return "Use: cap <dollars> [day|session], or cap off"
        config["cap"] = {"usd": usd, "per": per}
        return ""
    if words[0] == "trim" and len(words) == 2:
        chosen = config.setdefault("policies", {})
        if words[1] == "off":
            chosen["tool_output_cap"] = None
            return ""
        if not words[1].isdigit() or int(words[1]) < governor.MIN_TRIM:
            return f"Use: trim <tokens> ({governor.MIN_TRIM} or more), or trim off"
        chosen["tool_output_cap"] = {"cap_tokens": int(words[1])}
        return ""
    if words[0] == "policy" and len(words) == 3 and words[2] in ("on", "off"):
        try:
            from tokenops_engine.config import POLICY_TEMPLATES
        except Exception:  # noqa: BLE001 - the engine needs Python 3.10
            return "Policies need Python 3.10 or later."
        name = words[1]
        if name in POLICY_TEMPLATES and POLICY_TEMPLATES[name].requires_budget:
            return f"{name} needs a budget; set one with: saver cap <dollars> [day|session]"
        if name not in governor.TOOL_POLICIES or name not in POLICY_TEMPLATES:
            names = ", ".join(sorted(set(POLICY_TEMPLATES) & governor.TOOL_POLICIES))
            return f"Unknown policy {name}. Policies that work in an agent: {names}"
        chosen = config.setdefault("policies", {})
        chosen[name] = {} if words[2] == "on" else None
        return ""
    return (
        "Use: saver on | off | status | cap <dollars> [day|session] | trim <tokens> | "
        "policy <name> on|off"
    )


def saver_mode(
    action: str | list[str],
    status_lines: Callable[[], list[str]],
    extra: Callable[[], str] = lambda: "",
) -> str:
    from . import governor, surface

    words = action.split() if isinstance(action, str) else list(action) or ["status"]
    s = surface.current()
    config = settings.load_config()
    if words[0] in ("on", "off"):
        config["saver"] = words[0] == "on"
        settings.save_config(config)
    elif words[0] in ("cap", "trim", "policy"):
        error = _set(words, config)
        if error:
            return error
        settings.save_config(config)
    elif words[0] != "status":
        return _set(words, config)
    if not config.get("saver"):
        return f"Saver mode is off. Turn it on with {s.saver}"
    off = s.saver.rsplit(" ", 1)[0] + " off"
    lines = ["Saver mode is on.", *status_lines(), *governor.status_lines()]
    return "\n".join([*lines, f"Turn it off with {off}"]) + extra()


def main(
    argv: list[str] | None,
    diagnose: Callable[[int, int], Diagnosis],
    status_lines: Callable[[], list[str]],
    ab_report: Callable[[], str] = lambda: "",
    in_plugin: bool = True,
) -> None:
    from . import governor

    argv = sys.argv[1:] if argv is None else list(argv)
    if not argv or argv[0].isdigit() or argv[0].startswith("-") and argv[0] not in ("-h", "--help"):
        argv = ["doctor", *argv]  # `tokenops` on its own runs the doctor
    ap = argparse.ArgumentParser(prog="tokenops")
    sub = ap.add_subparsers(dest="cmd", required=True)
    doctor = sub.add_parser("doctor", help="why am I hitting my limit? (the default)")
    doctor.add_argument("since", nargs="?", type=int, help="days to look back (same as --days)")
    doctor.add_argument("--days", type=int, default=7)
    doctor.add_argument("--top", type=int, default=3, help="how many prompts to show")
    doctor.add_argument(
        "--redact", action="store_true", help="hide prompts and project names (for screenshots)"
    )
    doctor.add_argument("--color", choices=["auto", "always", "never"], default="auto")
    doctor.add_argument(
        "--card",
        nargs="?",
        const="",
        metavar="FILE.svg",
        help="also write a small picture of the summary (no prompts, projects or paths in it)",
    )
    saver = sub.add_parser("saver", help="on, off or status")
    saver.add_argument(
        "action", nargs="*", default=["status"], help="on, off, status, cap, trim, policy"
    )
    prices = sub.add_parser("prices", help="status, refresh, auto on, auto off")
    prices.add_argument("action", nargs="*", default=["status"])
    a = ap.parse_args(argv)
    if a.cmd == "saver":
        print(saver_mode(a.action, status_lines, ab_report))
        return
    if a.cmd == "prices":
        print(pricebook.command(" ".join(a.action)))
        return
    color = a.color == "always" or (
        a.color == "auto" and sys.stdout.isatty() and not os.environ.get("NO_COLOR")
    )
    ascii_only = "utf" not in (getattr(sys.stdout, "encoding", "") or "").lower()
    nudge = pricebook.before_report()
    days = a.since or a.days
    d = diagnose(days, a.top)
    d.saved = governor.saved(days)
    print(render(d, a.redact, color, ascii_only, in_plugin) + ab_report())
    if a.card is not None:
        print(card.write(d, a.card))
    if nudge:
        print(nudge)
