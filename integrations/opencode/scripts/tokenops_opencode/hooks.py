"""opencode hook handlers: the adapter from opencode's plugin hooks to the governor.

The plugin (``index.js``) forwards opencode's plugin hooks here as ``tokenops_hook.py <Event>``
with a JSON payload: ``SessionStart`` {session_id}, ``Prompt`` {session_id, prompt} (opencode's
``chat.message``), ``BeforeTool`` and ``AfterTool`` {session_id, tool_name, tool_input,
tool_output} (``tool.execute.before`` / ``.after``). Each is turned into a governor ``Event`` and the
``Decision`` into an agent-neutral answer the plugin applies: ``{"block": text}`` shows the text
and stops the prompt before any model call; ``{"tool_input": {...}}`` is merged over the tool's
arguments; ``{"refuse": text}`` refuses the call; after a tool, ``output`` replaces what the model reads, ``context`` is appended and
``stop`` aborts the turn.
"""

from __future__ import annotations

import os
import re

from tokenops_core import diagnostics, governor, mcp_auto, modes, rtk, settings
from tokenops_core.governor import Can, Event
from tokenops_core.sessions import last_response, project_name

from . import store


def config_text() -> str:
    """opencode's global config, lowercased, to see which savers are set up there."""
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    folder = os.path.join(base, "opencode")
    blob = ""
    for name in ("opencode.jsonc", "opencode.json", "config.json"):
        blob += settings.setup_text(os.path.join(folder, name)) + " "
    plugins = os.path.join(folder, "plugins")
    blob += " ".join(os.listdir(plugins)).lower() if os.path.isdir(plugins) else ""
    return blob


def active_savers() -> list[str]:
    blob = config_text()
    return [s for s in ("rtk", "caveman") if re.search(rf"\b{s}\b", blob)]


def rtk_status() -> str:
    if rtk.rtk_command() is None:
        return "off (rtk not found; install it from github.com/rtk-ai/rtk to use it)"
    if "rtk" in active_savers():
        return "off (RTK is set up in opencode itself; remove that first so nothing runs twice)"
    return "on (compacts shell output, keeps file reads, diffs and failing tests verbatim)"


def session_start(payload: dict) -> dict | None:
    sid = payload.get("session_id") or ""
    ready = {"rtk": rtk_status().startswith("on")}
    modes.start_session(sid, sid, ready)
    mcp = mcp_auto.at_start(payload.get("cwd") or os.getcwd(), store.mcp_logs)
    note = "\n".join(n for n in (diagnostics.ready_note(), mcp) if n)
    return {"message": note} if note else None


#: opencode's plugin hooks carry every decision: the plugin stops a prompt before the model call,
#: rewrites tool arguments, replaces or extends tool output and aborts the turn.
CAN = frozenset({Can.BLOCK, Can.CONTEXT, Can.COMMAND, Can.REFUSE, Can.OUTPUT, Can.STOP})


def _event(kind: str, payload: dict, **fields) -> Event:
    sid = payload.get("session_id") or ""
    return Event(
        kind,
        sid,
        last=lambda: last_response(store.read(sid)[0]) if sid else None,
        calls=lambda: governor.session_calls(*store.family_events(sid)) if sid else [],
        owner=lambda: store.root(sid) if sid else "",
        project=project_name(payload.get("cwd")),
        **fields,
    )


def prompt(payload: dict, now: float | None = None) -> dict | None:
    d = governor.handle(
        _event(governor.PROMPT, payload, prompt=payload.get("prompt") or "", now=now), CAN
    )
    return {"block": d.block} if d.block else None


def _command(payload: dict) -> str:
    if payload.get("tool_name") != store.SHELL:
        return ""
    cmd = (payload.get("tool_input") or {}).get("command")
    return cmd if isinstance(cmd, str) else ""


def before_tool(payload: dict) -> dict | None:
    command = _command(payload) if rtk_status().startswith("on") else ""
    # on Windows opencode's bash tool is PowerShell: the governor's default
    d = governor.handle(_event(governor.BEFORE_TOOL, payload, command=command), CAN)
    if d.refuse:
        return {"refuse": d.refuse}
    return {"tool_input": {"command": d.command}} if d.command else None


def after_tool(payload: dict) -> dict | None:
    """``{"output": text}`` replaces what the model reads, ``{"context": text}`` is appended to it,
    ``{"stop": text}`` ends the turn with that message."""
    out = payload.get("tool_output")
    d = governor.handle(
        _event(
            governor.AFTER_TOOL,
            payload,
            tool=payload.get("tool_name") or "",
            tool_input=payload.get("tool_input") or {},
            tool_output=out if isinstance(out, str) else str(out or ""),
            command=_command(payload),
        ),
        CAN,
    )
    answer: dict = {}
    if d.output is not None:
        answer["output"] = d.output
    if d.context:
        answer["context"] = d.context
    if d.block:
        answer["stop"] = d.block
    return answer or None


HANDLERS = {
    "SessionStart": session_start,
    "Prompt": prompt,
    "BeforeTool": before_tool,
    "AfterTool": after_tool,
}
