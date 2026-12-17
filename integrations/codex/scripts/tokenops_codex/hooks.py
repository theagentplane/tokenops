"""Codex hook handlers: resume guard, smart RTK and the saver A/B.

Codex sends ``session_id``, ``transcript_path`` (the rollout file), ``cwd`` and, per event,
``prompt`` or ``tool_name`` / ``tool_input`` / ``tool_response``. A held prompt is
``{"decision": "block", "reason": ...}``; a rewritten shell command is ``permissionDecision:
"allow"`` with ``updatedInput`` (Codex accepts ``updatedInput`` only with an allow).
"""

from __future__ import annotations

import os

from tokenops_core import abtest, guard, rtk, settings
from tokenops_core.sessions import last_response

from . import rollout

SHELL_TOOLS = ("Bash", "shell", "exec_command", "local_shell", "unified_exec")


def active_savers() -> list[str]:
    """Token savers set up in Codex itself (its hooks, config and AGENTS.md), read only."""
    blob = ""
    for name in ("hooks.json", "config.toml", "AGENTS.md"):
        try:
            with open(os.path.join(rollout.home(), name), encoding="utf-8") as f:
                blob += f.read().lower()
        except OSError:
            continue
    return [s for s in ("rtk", "caveman") if s in blob]


def rtk_status() -> str:
    if rtk.rtk_command() is None:
        return "off (rtk not found; install it from github.com/rtk-ai/rtk to use it)"
    if "rtk" in active_savers():
        return "off (RTK is set up in Codex itself; remove that first so nothing runs twice)"
    return "on (compacts shell output, keeps file reads, diffs and failing tests verbatim)"


def session_start(payload: dict) -> dict | None:
    if settings.load_config().get("saver"):
        testable = {"rtk": rtk_status().startswith("on")}
        abtest.pick(payload.get("session_id") or "", testable, payload.get("transcript_path") or "")
    return None


def user_prompt_submit(payload: dict, now: float | None = None) -> dict | None:
    if not settings.load_config().get("saver"):
        return None
    path = payload.get("transcript_path") or ""
    last = last_response(rollout.read(path)[0]) if path else None
    reason = guard.hold(last, payload.get("session_id") or "", now)
    return {"decision": "block", "reason": reason} if reason else None


def _command(payload: dict) -> str:
    if payload.get("tool_name") not in SHELL_TOOLS:
        return ""
    cmd = (payload.get("tool_input") or {}).get("command")
    return cmd if isinstance(cmd, str) else ""


def pre_tool_use(payload: dict) -> dict | None:
    command = _command(payload)
    if not command or not rtk_status().startswith("on"):
        return None
    new = rtk.for_session(payload.get("session_id") or "", command)
    if new is None:
        return None
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "allow",
            "updatedInput": {**(payload.get("tool_input") or {}), "command": new},
        }
    }


def post_tool_use(payload: dict) -> None:
    command = _command(payload)
    if command:
        rtk.after(payload.get("session_id") or "", command, str(payload.get("tool_response") or ""))


HANDLERS = {
    "SessionStart": session_start,
    "UserPromptSubmit": user_prompt_submit,
    "PreToolUse": pre_tool_use,
    "PostToolUse": post_tool_use,
}
