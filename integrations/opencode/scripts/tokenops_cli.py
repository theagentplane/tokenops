"""TokenOps for opencode, command line. The plugin's /tokenops-* commands run it.

tokenops [doctor] [--days N] [--redact]    Why am I hitting my limit? (doctor is the default)
tokenops saver [on|off|status]             Saver mode
tokenops prices [status|refresh|auto on|auto off]
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from tokenops_core import abtest, cli, doctor  # noqa: E402
from tokenops_opencode import hooks, store  # noqa: E402


def diagnose(days: int, top: int) -> doctor.Diagnosis:
    worst, prompts, tool, rtk = store.find(days, top)
    return doctor.build(days, worst, prompts, tool, rtk, None, hooks.active_savers())


def usage_per_prompt(session_id: str) -> float | None:
    """Mean usage per prompt of one session (the A/B stores the session id as its log)."""
    if not session_id:
        return None
    from tokenops_core.sessions import prompts

    found = prompts(store.read(session_id)[0], session_id, "", set())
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
