"""Gemini CLI hook handlers: resume guard, smart RTK and the saver A/B.

Gemini CLI sends ``session_id``, ``transcript_path``, ``cwd`` and, per event, ``prompt``
(``BeforeAgent``) or ``tool_name`` / ``tool_input`` / ``tool_response`` (``BeforeTool``,
``AfterTool``). ``{"decision": "deny", "reason": ...}`` on ``BeforeAgent`` holds the prompt;
``hookSpecificOutput.tool_input`` on ``BeforeTool`` is merged over the tool's arguments.
"""

from __future__ import annotations

import contextlib
import io
import os
import shlex

from tokenops_core import abtest, guard, rtk, settings
from tokenops_core.sessions import last_response

from . import chats


def active_savers() -> list[str]:
    """Token savers set up in Gemini CLI itself (settings and extensions), read only."""
    blob = ""
    try:
        with open(os.path.join(chats.home(), "settings.json"), encoding="utf-8") as f:
            blob = f.read().lower()
    except OSError:
        pass
    ext = os.path.join(chats.home(), "extensions")
    blob += " ".join(os.listdir(ext)).lower() if os.path.isdir(ext) else ""
    return [s for s in ("rtk", "caveman") if s in blob]


def rtk_status() -> str:
    if rtk.rtk_command() is None:
        return "off (rtk not found; install it from github.com/rtk-ai/rtk to use it)"
    if "rtk" in active_savers():
        return "off (RTK is set up in Gemini CLI itself; remove that first so nothing runs twice)"
    return "on (compacts shell output, keeps file reads, diffs and failing tests verbatim)"


def session_start(payload: dict) -> dict | None:
    if settings.load_config().get("saver"):
        testable = {"rtk": rtk_status().startswith("on")}
        abtest.pick(payload.get("session_id") or "", testable, payload.get("transcript_path") or "")
    return None


COMMAND = "TokenOps command:"


def run_command(prompt: str) -> dict | None:
    """Answer a /tokenops:* command here, so it costs no model call: the report is the reason."""
    first = prompt.strip().splitlines()[0] if prompt.strip() else ""
    if not first.startswith(COMMAND):
        return None
    import tokenops_cli

    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            tokenops_cli.main(shlex.split(first[len(COMMAND) :]))
    except SystemExit:
        pass
    return {"decision": "deny", "reason": out.getvalue().rstrip() or "TokenOps: no output."}


def before_agent(payload: dict, now: float | None = None) -> dict | None:
    answered = run_command(payload.get("prompt") or "")
    if answered:
        return answered
    if not settings.load_config().get("saver"):
        return None
    path = payload.get("transcript_path") or ""
    last = last_response(chats.read(path)[0]) if path and os.path.exists(path) else None
    reason = guard.hold(last, payload.get("session_id") or "", now)
    return {"decision": "deny", "reason": reason} if reason else None


def _command(payload: dict) -> str:
    if payload.get("tool_name") != chats.SHELL:
        return ""
    cmd = (payload.get("tool_input") or {}).get("command")
    return cmd if isinstance(cmd, str) else ""


def before_tool(payload: dict) -> dict | None:
    command = _command(payload)
    if not command or not rtk_status().startswith("on"):
        return None
    new = rtk.for_session(payload.get("session_id") or "", command)
    if new is None:
        return None
    return {"hookSpecificOutput": {"hookEventName": "BeforeTool", "tool_input": {"command": new}}}


def after_tool(payload: dict) -> None:
    command = _command(payload)
    if command:
        response = payload.get("tool_response") or {}
        out = response.get("llmContent") if isinstance(response, dict) else response
        rtk.after(payload.get("session_id") or "", command, str(out or ""))


HANDLERS = {
    "SessionStart": session_start,
    "BeforeAgent": before_agent,
    "BeforeTool": before_tool,
    "AfterTool": after_tool,
}
