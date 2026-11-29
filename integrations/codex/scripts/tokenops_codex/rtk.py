"""Safety-filtered adapter that delegates command reduction to an installed RTK binary."""

from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
from pathlib import Path

from . import store

VERBATIM = re.compile(r"^\s*(cat|head|tail|less|nl|sed\s+-n|git\s+(diff|show))\b")
TEST = re.compile(r"\b(pytest|jest|vitest|go\s+test|cargo\s+test|npm\s+(run\s+)?test|tox)\b")
FAILED = re.compile(r"(\b\d+\s+failed\b|\bFAILED\b|\bFAIL:|\bTraceback\b|\bError:)", re.I)
SAFE_GIT_STATUS = re.compile(r"^\s*git\s+status(?:\s+(?:--short|-s|--branch|-b|--porcelain))?\s*$")


def binary() -> list[str] | None:
    """Find RTK without assuming that it is installed."""
    custom = os.environ.get("TOKENOPS_RTK")
    if custom:
        return shlex.split(custom, posix=os.name != "nt")
    path = shutil.which("rtk")
    return [path] if path else None


def status() -> str:
    """Describe whether this adapter can safely run."""
    command = binary()
    if command is None:
        return "unavailable (install RTK from github.com/rtk-ai/rtk)"
    config_home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    config_file = config_home / "config.toml"
    try:
        existing = config_file.read_text(encoding="utf-8").lower()
    except OSError:
        existing = ""
    if "rtk hook" in existing or "rtk hook" in os.environ.get(
        "CODEX_HOOK_COMMANDS", ""
    ).lower():
        return "inactive (an RTK hook is configured; avoiding duplicate rewriting)"
    return "available"


def rewrite(command: str) -> str | None:
    """Return RTK's rewritten command unless exact output is important."""
    # Rewritten PreToolUse input carries permissionDecision=allow. Keep this
    # allow surface to one read-only command with no shell syntax or arbitrary args.
    if not command or not SAFE_GIT_STATUS.fullmatch(command):
        return None
    executable = binary()
    if executable is None:
        return None
    try:
        result = subprocess.run(
            [*executable, "rewrite", command],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    rewritten = result.stdout.strip()
    if result.returncode not in (0, 3) or not rewritten or rewritten == command.strip():
        return None
    if not re.fullmatch(r"rtk git status(?: --short|-s| --branch|-b| --porcelain)?", rewritten):
        return None
    return rewritten


def should_run(mode: str, arm: bool | None, experiment_session: bool = False) -> bool:
    """Whether this session is assigned RTK; experiment assignment stays fixed per session."""
    if mode == "off":
        return False
    if experiment_session:
        return bool(arm)
    return mode == "on"


def rewrite_payload(payload: dict) -> dict | None:
    """Build a Codex PreToolUse rewrite result when the current session is eligible."""
    if payload.get("tool_name") != "Bash":
        return None
    state = store.session(str(payload.get("session_id") or "unknown"))
    if not should_run(
        store.config().get("mode", "off"),
        state.get("rtk_arm"),
        bool(state.get("experiment_mode")),
    ):
        return None
    if not status().startswith("available"):
        return None
    tool_input = payload.get("tool_input") or {}
    command = str(tool_input.get("command") or "")
    rewritten = rewrite(command)
    if rewritten is None:
        return None
    state["rtk_rewrites"] = int(state.get("rtk_rewrites", 0)) + 1
    store.save_session(str(payload.get("session_id") or "unknown"), state)
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "allow",
            "updatedInput": {**tool_input, "command": rewritten},
        }
    }
