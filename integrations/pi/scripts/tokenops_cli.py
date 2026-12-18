"""TokenOps for Pi, command line. The extension's commands run it.

tokenops [doctor] [--days N] [--redact]    Why am I hitting my limit? (doctor is the default)
tokenops prices [status|refresh|auto on|auto off]
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from tokenops_core import cli, doctor  # noqa: E402
from tokenops_pi import session_files  # noqa: E402


def active_savers() -> list[str]:
    """Token savers set up in Pi itself (its extensions and settings), read only."""
    blob = ""
    folder = os.path.join(session_files.home(), "extensions")
    if os.path.isdir(folder):
        blob = " ".join(os.listdir(folder)).lower()
    try:
        with open(os.path.join(session_files.home(), "settings.json"), encoding="utf-8") as f:
            blob += f.read().lower()
    except OSError:
        pass
    return [s for s in ("rtk", "caveman") if s in blob]


def diagnose(days: int, top: int) -> doctor.Diagnosis:
    worst, prompts, tool, rtk = session_files.find(days, top)
    return doctor.build(days, worst, prompts, tool, rtk, None, active_savers())


def main(argv: list[str] | None = None) -> None:
    argv = sys.argv[1:] if argv is None else list(argv)
    if argv[:1] == ["saver"]:
        print("TokenOps has no saver mode for Pi yet; /tokenops-doctor and /tokenops-prices work.")
        return
    cli.main(argv, diagnose=diagnose, status_lines=lambda: [], in_plugin=False)


if __name__ == "__main__":
    main()
