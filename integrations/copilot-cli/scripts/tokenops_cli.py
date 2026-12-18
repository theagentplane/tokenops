"""TokenOps for Copilot CLI, command line. The plugin's /tokenops-* skills run it.

tokenops [doctor] [--days N] [--redact]    Why am I hitting my limit? (doctor is the default)
tokenops saver [on|off|status]             Saver mode
tokenops prices [status|refresh|auto on|auto off]
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from tokenops_copilot import events, hooks  # noqa: E402
from tokenops_core import abtest, cli, doctor  # noqa: E402


def diagnose(days: int, top: int) -> doctor.Diagnosis:
    worst, prompts, tool, rtk = events.find(days, top)
    return doctor.build(days, worst, prompts, tool, rtk, None, hooks.active_savers())


def usage_per_prompt(path: str) -> float | None:
    if not path or not os.path.exists(path):
        return None
    from tokenops_core.sessions import prompts

    found = prompts(events.read(path)[0], path, "", set())
    return sum(p.cost for p in found) / len(found) if found else None


def main(argv: list[str] | None = None) -> None:
    cli.main(
        argv,
        diagnose=diagnose,
        status_lines=lambda: [
            "  Resume guard: not available (Copilot CLI's hooks cannot hold a prompt)",
            f"  Smart RTK:    {hooks.rtk_status()}",
            "  Output cap:   on (trims a tool output over 8k tokens to its start and end)",
        ],
        ab_report=lambda: abtest.render(abtest.results(usage_per_prompt)),
    )


if __name__ == "__main__":
    main()
