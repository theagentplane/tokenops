"""TokenOps for Claude Code, command line. The plugin's slash commands call it through bin/tokenops.

tokenops [doctor] [--days N] [--redact]    Why am I hitting my limit? (doctor is the default)
tokenops saver [on|off|status]             Saver mode
tokenops saver set <saver> on|off|ab       One saver's setting
tokenops saver skills [restore <name>|all] Skills listed by name only, and what comes next
tokenops saver-eval                        What each saver saved or cost
tokenops prices [status|refresh|auto on|auto off]
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from tokenops_cc import ab, keepwarm, skills  # noqa: E402
from tokenops_cc.doctor import diagnose, mcp_logs  # noqa: E402
from tokenops_core import cli  # noqa: E402


def projects_dir() -> str:
    home = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
    return os.path.join(home, "projects")


def main(argv: list[str] | None = None) -> None:
    # run from the plugin folder (it has commands/), or from the PyPI package
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    cli.main(
        argv,
        diagnose=lambda days, top: diagnose(projects_dir(), days, os.getcwd(), top),
        tools=ab.tools,
        session_usage=ab.session_usage,
        mcp_logs=mcp_logs,
        own={"skills": skills.command},
        left=skills.still_short,
        hooks_note=lambda: keepwarm.note(os.environ.get("CLAUDE_CODE_SESSION_ID", "")),
        in_plugin=os.path.isdir(os.path.join(here, "commands")),
    )


if __name__ == "__main__":
    main()
