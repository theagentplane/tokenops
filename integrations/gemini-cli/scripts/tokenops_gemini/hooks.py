"""Gemini CLI hook handlers: the adapter from Gemini CLI's hooks to the governor.

Gemini CLI sends ``session_id``, ``transcript_path``, ``cwd`` and, per event, ``prompt``
(``BeforeAgent``) or ``tool_name`` / ``tool_input`` / ``tool_response`` (``BeforeTool``,
``AfterTool``). ``{"decision": "deny", "reason": ...}`` on ``BeforeAgent`` holds the prompt, and on
``BeforeTool`` refuses the call;
``hookSpecificOutput.tool_input`` on ``BeforeTool`` is merged over the tool's arguments.
On ``AfterTool``, ``decision: "deny"`` with a ``reason`` replaces the output the model reads,
``hookSpecificOutput.additionalContext`` is appended to it, and ``continue: false`` stops the turn.
Gemini CLI can do everything the governor asks for (``CAN``).
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import shlex

from tokenops_core import caps, diagnostics, governor, mcp_auto, modes, rtk, settings
from tokenops_core.governor import Can, Event
from tokenops_core.sessions import last_response, project_name

from . import chats


def active_savers() -> list[str]:
    """Token savers set up in Gemini CLI itself (settings and extensions), read only."""
    blob = settings.setup_text(os.path.join(chats.home(), "settings.json")) + " "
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
    sid = payload.get("session_id") or ""
    ready = {"rtk": rtk_status().startswith("on")}
    modes.start_session(sid, payload.get("transcript_path") or "", ready)
    mcp = mcp_auto.at_start(payload.get("cwd") or os.getcwd(), chats.mcp_logs)
    note = "\n".join(n for n in (diagnostics.ready_note(), mcp) if n)
    return {"systemMessage": note} if note else None


COMMAND = "TokenOps command:"


def run_command(prompt: str, payload: dict | None = None) -> dict | None:
    """Answer a /tokenops:* command here, so it costs no model call: the report is the reason."""
    first = prompt.strip().splitlines()[0] if prompt.strip() else ""
    if not first.startswith(COMMAND):
        return None
    import tokenops_cli

    payload = payload or {}
    caps.answering(payload.get("session_id") or "", payload.get("cwd") or "")

    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            tokenops_cli.main(shlex.split(first[len(COMMAND) :]))
    except SystemExit:
        pass
    return {"decision": "deny", "reason": out.getvalue().rstrip() or "TokenOps: no output."}


CAN = frozenset({Can.BLOCK, Can.CONTEXT, Can.COMMAND, Can.REFUSE, Can.OUTPUT, Can.STOP})


def _events(path: str) -> list:
    return chats.read(path)[0] if path and os.path.exists(path) else []


def _event(kind: str, payload: dict, **fields) -> Event:
    path = payload.get("transcript_path") or ""
    return Event(
        kind,
        payload.get("session_id") or "",
        last=lambda: last_response(_events(path)),
        calls=lambda: governor.session_calls(
            _events(path),
            *map(_events, chats.subagents(path, payload.get("session_id") or "")),
        ),
        log=path,
        project=project_name(payload.get("cwd")),
        **fields,
    )


def before_agent(payload: dict, now: float | None = None) -> dict | None:
    answered = run_command(payload.get("prompt") or "", payload)
    if answered:
        return answered
    d = governor.handle(
        _event(governor.PROMPT, payload, prompt=payload.get("prompt") or "", now=now), CAN
    )
    return {"decision": "deny", "reason": d.block} if d.block else None


def _command(payload: dict) -> str:
    if payload.get("tool_name") != chats.SHELL:
        return ""
    cmd = (payload.get("tool_input") or {}).get("command")
    return cmd if isinstance(cmd, str) else ""


def before_tool(payload: dict) -> dict | None:
    command = _command(payload) if rtk_status().startswith("on") else ""
    d = governor.handle(_event(governor.BEFORE_TOOL, payload, command=command), CAN)
    if d.refuse:
        return {"decision": "deny", "reason": d.refuse}
    if not d.command:
        return None
    return {
        "hookSpecificOutput": {"hookEventName": "BeforeTool", "tool_input": {"command": d.command}}
    }


def after_tool(payload: dict) -> dict | None:
    response = payload.get("tool_response") or {}
    out = response.get("llmContent") if isinstance(response, dict) else response
    text = out if isinstance(out, str) else json.dumps(out, default=str) if out else ""
    d = governor.handle(
        _event(
            governor.AFTER_TOOL,
            payload,
            tool=payload.get("tool_name") or "",
            tool_input=payload.get("tool_input") or {},
            tool_output=text,
            command=_command(payload),
        ),
        CAN,
    )
    answer: dict = {}
    if d.output is not None:
        answer.update(decision="deny", reason=d.output)
    if d.context:
        answer["hookSpecificOutput"] = {
            "hookEventName": "AfterTool",
            "additionalContext": d.context,
        }
    if d.block:
        answer.update({"continue": False, "stopReason": d.block})
    return answer or None


HANDLERS = {
    "SessionStart": session_start,
    "BeforeAgent": before_agent,
    "BeforeTool": before_tool,
    "AfterTool": after_tool,
}
