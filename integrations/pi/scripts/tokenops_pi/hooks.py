"""Pi event handlers: the adapter from Pi's extension events to the governor.

The extension (``index.js``) forwards Pi's events here as ``tokenops_hook.py <Event>`` with a JSON
payload of ``session_id``, ``session_file`` and, per event, ``prompt`` (``Prompt``, Pi's ``input``) or
``tool_name`` / ``tool_input`` / ``tool_output`` (``BeforeTool`` and ``AfterTool``, Pi's ``tool_call``
and ``tool_result``). The answer is agent-neutral: ``block`` holds the prompt and is shown to the
user, ``refuse`` refuses the tool call, ``command`` replaces the shell command, ``output`` replaces what the model reads, ``context``
is added to it and ``stop`` ends the turn. Pi can carry every decision (``CAN``).
"""

from __future__ import annotations

import os
import re

from tokenops_core import diagnostics, governor, modes, rtk, settings
from tokenops_core.governor import Can, Event
from tokenops_core.sessions import last_response, project_name

from . import session_files

CAN = frozenset({Can.BLOCK, Can.CONTEXT, Can.COMMAND, Can.REFUSE, Can.OUTPUT, Can.STOP})
#: Pi's shell tools. ``bash`` is Git Bash on Windows; ``powershell`` is optional there.
SHELLS = ("bash", "powershell")


def active_savers() -> list[str]:
    """Token savers set up in Pi itself (its settings and extensions), read only."""
    blob = settings.setup_text(os.path.join(session_files.home(), "settings.json")) + " "
    folder = os.path.join(session_files.home(), "extensions")
    blob += " ".join(os.listdir(folder)).lower() if os.path.isdir(folder) else ""
    return [s for s in ("rtk", "caveman") if re.search(rf"(?<![a-z0-9]){s}(?![a-z0-9])", blob)]


def rtk_status() -> str:
    if rtk.rtk_command() is None:
        return "off (rtk not found; install it from github.com/rtk-ai/rtk to use it)"
    if "rtk" in active_savers():
        return "off (RTK is set up in Pi itself; remove that first so nothing runs twice)"
    return "on (compacts shell output, keeps file reads, diffs and failing tests verbatim)"


def _event(kind: str, payload: dict, **fields) -> Event:
    path = payload.get("session_file") or ""
    return Event(
        kind,
        payload.get("session_id") or "",
        last=lambda: last_response(session_files.read(path)[0]) if path else None,
        calls=lambda: governor.session_calls(session_files.read(path)[0]) if path else [],
        log=path,
        project=project_name(payload.get("cwd")),
        powershell=payload.get("tool_name") == "powershell",
        **fields,
    )


def _command(payload: dict) -> str:
    if payload.get("tool_name") not in SHELLS:
        return ""
    cmd = (payload.get("tool_input") or {}).get("command")
    return cmd if isinstance(cmd, str) else ""


def session_start(payload: dict) -> dict | None:
    sid = payload.get("session_id") or ""
    ready = {"rtk": rtk_status().startswith("on")}
    modes.start_session(sid, payload.get("session_file") or "", ready)
    note = diagnostics.ready_note()
    return {"message": note} if note else None


def prompt(payload: dict, now: float | None = None) -> dict | None:
    d = governor.handle(
        _event(governor.PROMPT, payload, prompt=payload.get("prompt") or "", now=now), CAN
    )
    return {"block": d.block} if d.block else None


def before_tool(payload: dict) -> dict | None:
    command = _command(payload) if rtk_status().startswith("on") else ""
    d = governor.handle(_event(governor.BEFORE_TOOL, payload, command=command), CAN)
    if d.refuse:
        return {"refuse": d.refuse}
    return {"command": d.command} if d.command else None


def after_tool(payload: dict) -> dict | None:
    d = governor.handle(
        _event(
            governor.AFTER_TOOL,
            payload,
            tool=payload.get("tool_name") or "",
            tool_input=payload.get("tool_input") or {},
            tool_output=payload.get("tool_output") or "",
            command=_command(payload),
        ),
        CAN,
    )
    answer = {"output": d.output, "context": d.context or None, "stop": d.block or None}
    return {k: v for k, v in answer.items() if v is not None} or None


HANDLERS = {
    "SessionStart": session_start,
    "Prompt": prompt,
    "BeforeTool": before_tool,
    "AfterTool": after_tool,
}
