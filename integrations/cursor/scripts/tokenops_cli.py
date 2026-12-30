"""TokenOps for Cursor, command line. The plugin's /tokenops-* skills run it.

tokenops [doctor] [--days N] [--redact]    Why am I hitting my limit? (doctor is the default)
tokenops saver [on|off|status]             Saver mode
tokenops saver set <saver> on|off|ab       One saver's setting
tokenops saver-eval                        What each saver saved or cost
tokenops prices [status|refresh|auto on|auto off]
tokenops hooks [status|install|remove]     TokenOps' entries in ~/.cursor/hooks.json, which Cursor's
                                           new app needs; changing a saver adds them too
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from tokenops_core import cli, doctor, evaluate, overhead, settings  # noqa: E402
from tokenops_cursor import hooks, ledger, user_hooks  # noqa: E402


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
    argv = sys.argv[1:] if argv is None else list(argv)
    if argv[:1] == ["hooks"]:
        print(user_hooks.cli(argv[1:]))
        return
    changes = argv[:1] == ["saver"] and argv[1:2] not in ([], ["status"], ["mcp"])

    def hooks_note() -> str:
        """Asked for only while saver mode is on: a change to a saver adds the hooks it needs."""
        return (user_hooks.install() if changes else "") or user_hooks.silent_note()

    cli.main(
        argv,
        diagnose=diagnose,
        tools=lambda: {"rtk": hooks.rtk_status()},
        session_usage=session_usage,
        mcp_logs=ledger.mcp_logs,
        hooks_note=hooks_note,
    )
    # The doctor needs the hooks with saver mode off too: they record the usage it reads.
    is_doctor = argv[:1] not in (["saver"], ["saver-eval"], ["prices"], ["send-diagnostics"])
    if is_doctor and not settings.load_config().get("saver"):
        note = user_hooks.silent_note()
        if note:
            print("\n" + note)


if __name__ == "__main__":
    main()
