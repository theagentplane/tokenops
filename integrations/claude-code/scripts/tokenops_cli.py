"""TokenOps for Claude Code, command line. The plugin's slash commands call it through bin/tokenops.

tokenops [doctor] [--days N] [--redact]    Why am I hitting my limit? (doctor is the default)
tokenops saver [on|off|status]             Saver mode
"""

from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from tokenops_cc import ab, caveman, rtk, settings  # noqa: E402
from tokenops_cc.doctor import diagnose, render  # noqa: E402


def projects_dir() -> str:
    home = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
    return os.path.join(home, "projects")


def saver_mode(action: str) -> str:
    config = settings.load_config()
    if action in ("on", "off"):
        config["saver"] = action == "on"
        settings.save_config(config)
    if not config.get("saver"):
        return "Saver mode is off. Turn it on with /tokenops:saver on"
    return (
        "Saver mode is on.\n"
        "  Resume guard: on (holds the first message after the cache expires, once)\n"
        f"  Smart RTK:    {rtk.status()}\n"
        f"  caveman:      {caveman.status()}\n"
        "Turn it off with /tokenops:saver off" + ab.render(ab.results())
    )


def main(argv: list[str] | None = None) -> None:
    argv = sys.argv[1:] if argv is None else list(argv)
    if not argv or argv[0].startswith("-") and argv[0] not in ("-h", "--help"):
        argv = ["doctor", *argv]  # `tokenops` on its own runs the doctor
    ap = argparse.ArgumentParser(prog="tokenops")
    sub = ap.add_subparsers(dest="cmd", required=True)
    doctor = sub.add_parser("doctor", help="why am I hitting my limit? (the default)")
    doctor.add_argument("--days", type=int, default=7)
    doctor.add_argument("--top", type=int, default=3, help="how many prompts to show")
    doctor.add_argument(
        "--redact", action="store_true", help="hide prompts and project names (for screenshots)"
    )
    doctor.add_argument("--color", choices=["auto", "always", "never"], default="auto")
    saver = sub.add_parser("saver", help="on, off or status")
    saver.add_argument("action", nargs="?", default="status", choices=["on", "off", "status"])
    a = ap.parse_args(argv)
    if a.cmd == "saver":
        print(saver_mode(a.action))
        return
    color = a.color == "always" or (
        a.color == "auto" and sys.stdout.isatty() and not os.environ.get("NO_COLOR")
    )
    ascii_only = "utf" not in (getattr(sys.stdout, "encoding", "") or "").lower()
    # run from the plugin folder (it has commands/), or from the PyPI package
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    in_plugin = os.path.isdir(os.path.join(here, "commands"))
    d = diagnose(projects_dir(), a.days, os.getcwd(), a.top)
    print(render(d, a.redact, color, ascii_only, in_plugin) + ab.render(ab.results()))


if __name__ == "__main__":
    main()
