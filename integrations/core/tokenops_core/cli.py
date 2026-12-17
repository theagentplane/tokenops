"""The command line every plugin shares: doctor, saver and prices.

tokenops [doctor] [--days N] [--redact]    Why am I hitting my limit? (doctor is the default)
tokenops saver [on|off|status]             Saver mode
tokenops prices [status|refresh|auto on|auto off]

A plugin passes what differs: how to diagnose its logs, its saver status lines, and the A/B
report.
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Callable

from . import pricebook, settings
from .doctor import Diagnosis, render


def saver_mode(
    action: str, status_lines: Callable[[], list[str]], extra: Callable[[], str] = lambda: ""
) -> str:
    from . import surface

    s = surface.current()
    config = settings.load_config()
    if action in ("on", "off"):
        config["saver"] = action == "on"
        settings.save_config(config)
    if not config.get("saver"):
        return f"Saver mode is off. Turn it on with {s.saver}"
    off = s.saver.rsplit(" ", 1)[0] + " off"
    return "\n".join(["Saver mode is on.", *status_lines(), f"Turn it off with {off}"]) + extra()


def main(
    argv: list[str] | None,
    diagnose: Callable[[int, int], Diagnosis],
    status_lines: Callable[[], list[str]],
    ab_report: Callable[[], str] = lambda: "",
    in_plugin: bool = True,
) -> None:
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
    saver = sub.add_parser("saver", help="on, off or status")
    saver.add_argument("action", nargs="?", default="status", choices=["on", "off", "status"])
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
    print(render(d, a.redact, color, ascii_only, in_plugin) + ab_report())
    if nudge:
        print(nudge)
