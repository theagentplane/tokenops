"""TokenOps for opencode, command line. The plugin's /tokenops-* commands run it.

tokenops [doctor] [--days N] [--redact]    Why am I hitting my limit? (doctor is the default)
tokenops saver [on|off|status]             Saver mode
tokenops saver set <saver> on|off|ab       One saver's setting
tokenops saver-eval                        What each saver saved or cost
tokenops prices [status|refresh|auto on|auto off]
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from tokenops_core import cli, doctor, evaluate, overhead  # noqa: E402
from tokenops_opencode import hooks, store  # noqa: E402


def diagnose(days: int, top: int) -> doctor.Diagnosis:
    worst, prompts, tool, rtk = store.find(days, top)
    logs = overhead.recent([store.path()], days)
    return doctor.build(
        days, worst, prompts, tool, rtk, None, hooks.active_savers(), logs=logs, cwd=os.getcwd()
    )


def session_usage(session_id: str) -> evaluate.Session | None:
    """What one session used (its log, for the A/B, is its id in opencode's database)."""
    return evaluate.from_events(store.read(session_id)[0]) if session_id else None


def main(argv: list[str] | None = None) -> None:
    cli.main(
        argv,
        diagnose=diagnose,
        tools=lambda: {"rtk": hooks.rtk_status()},
        session_usage=session_usage,
        mcp_logs=store.mcp_logs,
    )


if __name__ == "__main__":
    main()
