"""TokenOps for Gemini CLI, command line. The extension's commands run it.

tokenops [doctor] [--days N] [--redact]    Why am I hitting my limit? (doctor is the default)
tokenops saver [on|off|status]             Saver mode
tokenops prices [status|refresh|auto on|auto off]
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from tokenops_core import abtest, cli, doctor  # noqa: E402
from tokenops_gemini import chats, hooks  # noqa: E402


def diagnose(days: int, top: int) -> doctor.Diagnosis:
    worst, prompts, tool, rtk = chats.find(days, top)
    active = hooks.active_savers()
    return doctor.build(days, worst, prompts, tool, rtk, None, active)


def usage_per_prompt(path: str) -> float | None:
    if not path or not os.path.exists(path):
        return None
    from tokenops_core.sessions import prompts

    found = prompts(chats.read(path)[0], path, "", set())
    return sum(p.cost for p in found) / len(found) if found else None


def main(argv: list[str] | None = None) -> None:
    cli.main(
        argv,
        diagnose=diagnose,
        status_lines=lambda: [
            "  Resume guard: on (holds the first message after the cache expires, once)",
            f"  Smart RTK:    {hooks.rtk_status()}",
        ],
        ab_report=lambda: abtest.render(abtest.results(usage_per_prompt)),
    )


if __name__ == "__main__":
    main()
