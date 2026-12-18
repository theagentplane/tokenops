"""Claude Code's tool hooks: smart RTK on Bash, and the governor's tool policies on every tool.

When RTK's own hook is installed in Claude Code, smart RTK stays off so a command is never
rewritten twice.
"""

from __future__ import annotations

import json

from tokenops_core import governor
from tokenops_core.rtk import FAILED, TEST, VERBATIM, for_session, rewrite, rtk_command

from . import savers, settings

__all__ = [
    "FAILED",
    "TEST",
    "VERBATIM",
    "for_session",
    "post_tool_use",
    "pre_tool_use",
    "rewrite",
    "status",
]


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
    from .guard import CAN, event

    tool_input = payload.get("tool_input") or {}
    command = str(tool_input.get("command") or "")
    if payload.get("tool_name") != "Bash" or not command or not _active():
        return None
    d = governor.handle(
        event(governor.BEFORE_TOOL, payload, command=command, powershell=False), CAN
    )  # Claude Code runs Bash, Git Bash on Windows
    if not d.command:
        return None
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "updatedInput": {**tool_input, "command": d.command},
        }
    }


def post_tool_use(payload: dict) -> dict | None:
    """Remember failed test runs for RTK; run the governor's tool policies on the result."""
    from .guard import CAN, event

    response = payload.get("tool_response")
    text = response if isinstance(response, str) else json.dumps(response, default=str)
    bash = payload.get("tool_name") == "Bash"
    d = governor.handle(
        event(
            governor.AFTER_TOOL,
            payload,
            tool=payload.get("tool_name") or "",
            tool_input=payload.get("tool_input") or {},
            tool_output=text or "",
            command=str((payload.get("tool_input") or {}).get("command") or "") if bash else "",
        ),
        CAN,
    )
    answer: dict = {}
    if d.context:
        answer["hookSpecificOutput"] = {
            "hookEventName": "PostToolUse",
            "additionalContext": d.context,
        }
    if d.block:
        answer.update({"continue": False, "stopReason": d.block})
    return answer or None
