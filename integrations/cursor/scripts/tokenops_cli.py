"""TokenOps for Cursor, command line. The plugin's /tokenops-* skills run it.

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
from tokenops_cursor import hooks, ledger  # noqa: E402


def diagnose(days: int, top: int) -> doctor.Diagnosis:
    worst, prompts, tool, rtk = ledger.find(days, top)
    logs = overhead.recent([ledger.path()], days)
    return doctor.build(
        days, worst, prompts, tool, rtk, None, hooks.active_savers(), logs=logs, cwd=os.getcwd()
    )


def session_usage(conversation: str) -> evaluate.Session | None:
    conv = ledger.read(conversation=conversation).get(conversation) if conversation else None
    if conv is None:
        return None
    found = ledger.prompts(conv)
    return evaluate.used([c for p in found for c in p.calls], len(found))


def main(argv: list[str] | None = None) -> None:
    cli.main(
        argv,
        diagnose=diagnose,
        tools=lambda: {"rtk": hooks.rtk_status()},
        session_usage=session_usage,
        mcp_logs=ledger.mcp_logs,
    )


if __name__ == "__main__":
    main()
