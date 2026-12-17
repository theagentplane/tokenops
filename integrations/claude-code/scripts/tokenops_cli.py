"""TokenOps for Claude Code, command line. The plugin's slash commands call it through bin/tokenops.

tokenops [doctor] [--days N] [--redact]    Why am I hitting my limit? (doctor is the default)
tokenops saver [on|off|status]             Saver mode
tokenops prices [status|refresh|auto on|auto off]
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from tokenops_cc import ab, caveman, rtk  # noqa: E402
from tokenops_cc.doctor import diagnose  # noqa: E402
from tokenops_core import cli  # noqa: E402


def projects_dir() -> str:
    home = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
    return os.path.join(home, "projects")


def status_lines() -> list[str]:
    return [
        "  Resume guard: on (holds the first message after the cache expires, once)",
        f"  Smart RTK:    {rtk.status()}",
        f"  caveman:      {caveman.status()}",
    ]


def main(argv: list[str] | None = None) -> None:
    # run from the plugin folder (it has commands/), or from the PyPI package
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    cli.main(
        argv,
        diagnose=lambda days, top: diagnose(projects_dir(), days, os.getcwd(), top),
        status_lines=status_lines,
        ab_report=lambda: ab.render(ab.results()),
        in_plugin=os.path.isdir(os.path.join(here, "commands")),
    )


if __name__ == "__main__":
    main()
