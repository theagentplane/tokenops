"""Smart RTK in Claude Code: the core's rewrite rules (``tokenops_core.rtk``) on Bash hooks.

When RTK's own hook is installed in Claude Code, smart RTK stays off so a command is never
rewritten twice.
"""

from __future__ import annotations

from tokenops_core.rtk import FAILED, TEST, VERBATIM, for_session, rewrite, rtk_command
from tokenops_core.rtk import after as _after

from . import savers, settings

__all__ = ["FAILED", "TEST", "VERBATIM", "post_tool_use", "pre_tool_use", "rewrite", "status"]


def status() -> str:
    if rtk_command() is None:
        return "off (rtk not found; install it from github.com/rtk-ai/rtk to use it)"
    if "rtk" in savers.detect():
        return "off (RTK's own hook is installed; remove it from your Claude Code settings first)"
    return "on (compacts shell output, keeps file reads, diffs and failing tests verbatim)"


def _active() -> bool:
    return bool(settings.load_config().get("saver")) and status().startswith("on")


def pre_tool_use(payload: dict) -> dict | None:
    """Rewrite a Bash command to its RTK form when that is safe."""
    tool_input = payload.get("tool_input") or {}
    command = str(tool_input.get("command") or "")
    if payload.get("tool_name") != "Bash" or not command or not _active():
        return None
    new = for_session(payload.get("session_id") or "unknown", command)
    if new is None:
        return None
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "updatedInput": {**tool_input, "command": new},
        }
    }


def post_tool_use(payload: dict) -> None:
    """Remember whether the last test run failed, so the next one is shown in full."""
    if payload.get("tool_name") != "Bash":
        return None
    command = str((payload.get("tool_input") or {}).get("command") or "")
    _after(payload.get("session_id") or "unknown", command, str(payload.get("tool_response") or ""))
    return None
