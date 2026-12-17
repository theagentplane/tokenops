"""Smart RTK: compact shell output with RTK only where the model does not need it verbatim.

RTK (rtk-ai/rtk) rewrites a shell command to its compact form (``git status`` -> ``rtk git
status``). TokenOps asks the installed ``rtk`` for that rewrite (``rtk rewrite``, the call RTK's
own hook makes) and applies it, except for:

* reads of a file (``cat``, ``head``, ``tail``, ``sed -n``, ``nl``) and ``git diff``/``git show``:
  the model often edits next and needs the exact text;
* a test run right after a test run that failed: the model needs the full failure.

RTK stays its own install (its engine is BSL 1.1; TokenOps never bundles it). Each surface
decides whether RTK's own hook is installed there, and does the hook I/O.
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess

from . import settings

VERBATIM = re.compile(r"^\s*(cat|head|tail|less|nl|sed\s+-n|git\s+(diff|show))\b")
TEST = re.compile(r"\b(pytest|jest|vitest|go\s+test|cargo\s+test|npm\s+(run\s+)?test|tox)\b")
FAILED = re.compile(r"\b(\d+\s+failed|FAILED|FAIL:|Traceback|Error:)", re.IGNORECASE)
#: Shell commands whose output RTK can compact (for the doctor's ceiling, not the rewrite).
RTK_CMD = re.compile(
    r"^\s*(git|ls|cat|head|tail|grep|rg|find|tree|wc|pytest|python3? -m pytest|npm|npx|pnpm|yarn|"
    r"bun|cargo|go (test|build)|tsc|eslint|jest|vitest|make|docker|kubectl|curl)\b"
)


def rtk_command() -> list[str] | None:
    """How to run rtk: ``$TOKENOPS_RTK`` (for tests) or ``rtk`` on PATH."""
    custom = os.environ.get("TOKENOPS_RTK")
    if custom:
        return [part.strip('"') for part in shlex.split(custom, posix=False)]
    found = shutil.which("rtk")
    return [found] if found else None


def rewrite(command: str, last_test_failed: bool) -> str | None:
    if VERBATIM.match(command) or (last_test_failed and TEST.search(command)):
        return None
    rtk = rtk_command()
    if rtk is None:
        return None
    try:
        r = subprocess.run([*rtk, "rewrite", command], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return None
    new = r.stdout.strip()
    if r.returncode not in (0, 3) or not new or new == command.strip():
        return None  # 1: nothing to rewrite, 2: denied
    return new


def for_session(session_id: str, command: str) -> str | None:
    """The command to run instead, for a session with saver mode on, or None."""
    if not command or not settings.load_config().get("saver"):
        return None
    state = settings.load_session(session_id or "unknown")
    if state.get("arms", {}).get("rtk") is False:
        return None  # the A/B test has RTK off in this session
    return rewrite(command, state.get("last_test_failed", False))


def after(session_id: str, command: str, output: str) -> None:
    """Remember whether the last test run failed, so the next one is shown in full."""
    if not TEST.search(command or ""):
        return
    sid = session_id or "unknown"
    state = settings.load_session(sid)
    state["last_test_failed"] = bool(FAILED.search(output or ""))
    settings.save_session(sid, state)
