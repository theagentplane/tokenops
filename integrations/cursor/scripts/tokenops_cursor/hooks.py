"""Cursor hook handlers: the adapter from Cursor's hooks to the ledger and the governor.

Cursor sends snake_case JSON with ``conversation_id``, ``generation_id``, ``model`` and
``workspace_roots`` on every hook (docs: cursor.com/docs/hooks).

* ``beforeSubmitPrompt`` (``prompt``) records the prompt; answering ``continue: false`` with a
  ``user_message`` holds it, so the resume guard and the spend caps run here. Cursor
  reports tokens when a turn ends, so a cap cannot act inside one: it never refuses a tool call.
* ``preToolUse`` for the ``Shell`` tool: ``updated_input`` replaces the tool's input, which is
  how smart RTK rewrites a command. ``beforeShellExecution`` cannot change a command.
* ``postToolUse`` (``tool_output``, a JSON string) records the call; ``additional_context`` is
  added after the result, and ``updated_mcp_tool_output`` replaces it, for MCP tools only. So
  trim and prune replace MCP results and, for Cursor's own tools, leave the agent a note.
* ``afterAgentResponse`` and ``stop`` carry the turn's ``input_tokens``, ``output_tokens``,
  ``cache_read_tokens`` and ``cache_write_tokens`` in the IDE (not in ``cursor-agent -p``).
"""

from __future__ import annotations

import json
import os
import re

from tokenops_core import governor, modes, rtk, settings
from tokenops_core.governor import Can, Event
from tokenops_core.sessions import project_name

from . import ledger

CAN = frozenset({Can.BLOCK, Can.CONTEXT, Can.COMMAND})
SHELL = "Shell"
MCP = "MCP:"


def home() -> str:
    return os.environ.get("TOKENOPS_CURSOR_HOME") or os.path.join(
        os.path.expanduser("~"), ".cursor"
    )


def active_savers() -> list[str]:
    """Token savers set up in Cursor itself (plugins, user hooks), read only."""
    blob = ""
    path = os.path.join(home(), "plugins")
    for root, dirs, files in os.walk(path) if os.path.isdir(path) else ():
        blob += " ".join(d for d in dirs + files if "tokenops" not in d.lower()).lower() + " "
        if root.count(os.sep) - path.count(os.sep) >= 2:
            dirs[:] = []
    blob += settings.setup_text(os.path.join(home(), "hooks.json"))
    return [s for s in ("rtk", "caveman") if re.search(rf"\b{s}\b", blob)]


def rtk_status() -> str:
    if rtk.rtk_command() is None:
        return "off (rtk not found; install it from github.com/rtk-ai/rtk to use it)"
    if "rtk" in active_savers():
        return "off (RTK is set up in Cursor itself; remove that first so nothing runs twice)"
    return "on (compacts shell output, keeps file reads, diffs and failing tests verbatim)"


def _sid(payload: dict) -> str:
    return str(payload.get("conversation_id") or payload.get("session_id") or "")


def _event(kind: str, payload: dict, **fields) -> Event:
    sid = _sid(payload)

    def calls() -> list:
        conv = ledger.read(conversation=sid).get(sid)
        return ledger.calls(conv) if conv else []

    return Event(
        kind,
        sid,
        last=lambda: ledger.last_response(sid),
        calls=calls,
        project=project_name(ledger.cwd(payload)),
        **fields,
    )


def session_start(payload: dict) -> dict | None:
    sid = _sid(payload)
    modes.start_session(sid, sid, {"rtk": rtk_status().startswith("on")})
    return None


def before_submit_prompt(payload: dict) -> dict | None:
    text = payload.get("prompt") if isinstance(payload.get("prompt"), str) else ""
    sid = _sid(payload)
    if sid and not settings.load_session(sid).get("arms"):
        session_start(payload)  # sessionStart is fire-and-forget; draw here if it was missed
    d = governor.handle(_event(governor.PROMPT, payload, prompt=text), CAN)
    if d.block:
        return {"continue": False, "user_message": d.block}
    # Recorded only once it is sent: a held prompt is not a turn.
    row = {"k": "p", **ledger.ids(payload), "text": text[: ledger.TEXT_CHARS]}
    ledger.append({**row, "cwd": ledger.cwd(payload)})
    return None


def _input(payload: dict) -> dict:
    args = payload.get("tool_input")
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            return {}
    return args if isinstance(args, dict) else {}


def _command(payload: dict) -> str:
    if payload.get("tool_name") != SHELL:
        return ""
    cmd = _input(payload).get("command")
    return cmd if isinstance(cmd, str) else ""


def pre_tool_use(payload: dict) -> dict | None:
    command = _command(payload) if rtk_status().startswith("on") else ""
    if not command:
        return None
    d = governor.handle(_event(governor.BEFORE_TOOL, payload, command=command), CAN)
    # updated_input replaces the whole input, so the other fields are kept. No permission: the
    # user's own allow and deny rules still decide whether the command runs.
    return {"updated_input": {**_input(payload), "command": d.command}} if d.command else None


def _output_text(raw) -> tuple[str, object]:
    """(what the model read, the parsed output): Cursor sends ``tool_output`` as a JSON string."""
    parsed = raw
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
        except ValueError:
            return raw, raw
    if isinstance(parsed, str):
        return parsed, parsed
    if isinstance(parsed, dict):
        for key in ("output", "stdout", "content", "result", "text"):
            v = parsed.get(key)
            if isinstance(v, str):
                return v, parsed
        content = parsed.get("content")
        if isinstance(content, list):
            texts = [c.get("text") for c in content if isinstance(c, dict)]
            return "\n".join(t for t in texts if isinstance(t, str)), parsed
    return (json.dumps(parsed) if parsed is not None else ""), parsed


def _mcp_output(parsed: object, text: str) -> object:
    """The MCP result with its text replaced, in the shape it came in."""
    if isinstance(parsed, dict) and isinstance(parsed.get("content"), list):
        return {**parsed, "content": [{"type": "text", "text": text}]}
    return text


def post_tool_use(payload: dict) -> dict | None:
    tool = str(payload.get("tool_name") or "")
    text, parsed = _output_text(payload.get("tool_output"))
    command = _command(payload)
    mcp = tool.startswith(MCP)
    row = {"k": "t", **ledger.ids(payload), "n": len(text), "rtk": ledger.is_rtk(command)}
    ledger.append({**row, "mcp": True} if mcp else row)
    can = CAN | {Can.OUTPUT} if mcp else CAN
    d = governor.handle(
        _event(
            governor.AFTER_TOOL,
            payload,
            tool=tool,
            tool_input=_input(payload),
            tool_output=text,
            command=command,
        ),
        can,
    )
    answer: dict = {}
    if d.output is not None and mcp:
        answer["updated_mcp_tool_output"] = _mcp_output(parsed, d.output)
    if d.context:
        answer["additional_context"] = d.context
    return answer or None


def turn_usage(payload: dict) -> dict | None:
    row = ledger.usage_row(payload)
    if row:
        ledger.append(row)
    return None


HANDLERS = {
    "sessionStart": session_start,
    "beforeSubmitPrompt": before_submit_prompt,
    "preToolUse": pre_tool_use,
    "postToolUse": post_tool_use,
    "afterAgentResponse": turn_usage,
    "stop": turn_usage,
}
