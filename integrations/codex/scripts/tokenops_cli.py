"""TokenOps for Codex, command line. The plugin's skills run it.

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

from tokenops_codex import hooks, rollout  # noqa: E402
from tokenops_core import cli, doctor, evaluate, overhead  # noqa: E402


def diagnose(days: int, top: int) -> doctor.Diagnosis:
    worst, prompts, tool, rtk = rollout.find(days, top)
    active = hooks.active_savers()
    logs = overhead.recent(rollout.files(), days)
    return doctor.build(days, worst, prompts, tool, rtk, None, active, logs=logs, cwd=os.getcwd())


def session_usage(path: str) -> evaluate.Session | None:
    if not path or not os.path.exists(path):
        return None
    return evaluate.from_events(rollout.read(path)[0])


def main(argv: list[str] | None = None) -> None:
    cli.main(
        argv,
        diagnose=diagnose,
        tools=lambda: {"rtk": hooks.rtk_status()},
        session_usage=session_usage,
        mcp_logs=rollout.mcp_logs,
        hooks_note=hooks.silent_note,
    )


if __name__ == "__main__":
    main()
