"""Copilot CLI hook handlers: the adapter from Copilot CLI's plugin hooks to the governor.

Copilot CLI sends camelCase JSON with ``sessionId`` and ``cwd`` and, per event, ``toolName`` and
``toolArgs`` (``preToolUse``) plus ``toolResult`` {resultType, textResultForLlm}
(``postToolUse``). ``modifiedArgs`` on ``preToolUse`` replaces the tool's arguments;
``modifiedResult`` on ``postToolUse`` replaces what the model reads and ``additionalContext`` is
appended to it. A command hook's output on ``userPromptSubmitted`` is ignored, so Copilot CLI
cannot hold a prompt: the resume guard does not run here, and a spend cap refuses the tool calls
(``permissionDecision: "deny"``) but not the message (``CAN``).
"""

from __future__ import annotations

import os
import re

from tokenops_core import governor, mcp_auto, modes, rtk, settings
from tokenops_core.governor import Can, Event
from tokenops_core.sessions import last_response, project_name

from . import events

CAN = frozenset({Can.CONTEXT, Can.COMMAND, Can.REFUSE, Can.OUTPUT})


def active_savers() -> list[str]:
    """Token savers set up in Copilot CLI itself (plugins, hooks, settings), read only."""
    blob = ""
    for folder in ("installed-plugins", "hooks"):
        path = os.path.join(events.home(), folder)
        for root, dirs, files in os.walk(path) if os.path.isdir(path) else ():
            blob += " ".join(dirs + files).lower() + " "
            if root.count(os.sep) - path.count(os.sep) >= 2:
                dirs[:] = []
    blob += settings.setup_text(os.path.join(events.home(), "settings.json"))
    return [s for s in ("rtk", "caveman") if re.search(rf"\b{s}\b", blob)]


def rtk_status() -> str:
    if rtk.rtk_command() is None:
        return "off (rtk not found; install it from github.com/rtk-ai/rtk to use it)"
    if "rtk" in active_savers():
        return "off (RTK is set up in Copilot CLI itself; remove that first so nothing runs twice)"
    return "on (compacts shell output, keeps file reads, diffs and failing tests verbatim)"


def _log(payload: dict) -> str:
    sid = payload.get("sessionId") or ""
    return events.session_log(sid) if sid else ""


def _events(path: str) -> list:
    return events.read(path)[0] if path and os.path.exists(path) else []


def session_start(payload: dict) -> dict | None:
    sid = payload.get("sessionId") or ""
    ready = {"rtk": rtk_status().startswith("on")}
    modes.start_session(sid, _log(payload), ready)
    # Copilot CLI shows nothing from this hook, so the next TokenOps command says it
    mcp_auto.at_start(payload.get("cwd") or os.getcwd(), events.mcp_logs, shown=False)
    return None


def _event(kind: str, payload: dict, **fields) -> Event:
    path = _log(payload)
    return Event(
        kind,
        payload.get("sessionId") or "",
        last=lambda: last_response(_events(path)),
        calls=lambda: governor.session_calls(_events(path)),
        log=path,
        project=project_name(payload.get("cwd")),
        **fields,
    )


def user_prompt_submitted(payload: dict) -> None:
    """Cannot hold the prompt; notes whether it is a TokenOps command, which runs at a cap too."""
    governor.handle(_event(governor.PROMPT, payload, prompt=payload.get("prompt") or ""), CAN)


def _args(payload: dict) -> dict:
    args = payload.get("toolArgs")
    return args if isinstance(args, dict) else {}


def _command(payload: dict) -> str:
    if payload.get("toolName") not in events.SHELLS:
        return ""
    cmd = _args(payload).get("command")
    return cmd if isinstance(cmd, str) else ""


def pre_tool_use(payload: dict) -> dict | None:
    command = _command(payload) if rtk_status().startswith("on") else ""
    powershell = payload.get("toolName") == "powershell"  # RTK runs only plain program calls there
    d = governor.handle(
        _event(governor.BEFORE_TOOL, payload, command=command, powershell=powershell), CAN
    )
    if d.refuse:
        return {"permissionDecision": "deny", "permissionDecisionReason": d.refuse}
    # modifiedArgs replaces every argument, so the others are kept. No permissionDecision: the
    # user's own permission rules still decide whether the command runs.
    return {"modifiedArgs": {**_args(payload), "command": d.command}} if d.command else None


def post_tool_use(payload: dict) -> dict | None:
    result = payload.get("toolResult") or {}
    text = result.get("textResultForLlm") if isinstance(result, dict) else None
    if not isinstance(text, str):
        return None
    d = governor.handle(
        _event(
            governor.AFTER_TOOL,
            payload,
            tool=payload.get("toolName") or "",
            tool_input=_args(payload),
            tool_output=text,
            command=_command(payload),
        ),
        CAN,
    )
    answer: dict = {}
    if d.output is not None:
        answer["modifiedResult"] = {"resultType": "success", "textResultForLlm": d.output}
    if d.context:
        answer["additionalContext"] = d.context
    return answer or None


HANDLERS = {
    "sessionStart": session_start,
    "userPromptSubmitted": user_prompt_submitted,
    "preToolUse": pre_tool_use,
    "postToolUse": post_tool_use,
}
