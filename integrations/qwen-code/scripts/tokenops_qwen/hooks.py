"""Qwen Code hook handlers: the adapter from Qwen Code's hooks to the governor.

Qwen Code forked Gemini CLI but its hooks follow Claude Code's: ``session_id``, ``transcript_path``
and, per event, ``prompt`` (``UserPromptSubmit``) or ``tool_name`` / ``tool_input`` /
``tool_response`` {llmContent, returnDisplay} (``PreToolUse``, ``PostToolUse``).
``{"decision": "block", "reason": ...}`` holds a prompt; ``permissionDecision:
"deny"`` refuses a tool call; ``updatedInput`` replaces a tool's whole
input, ``updatedToolOutput.llmContent`` what the model reads, ``additionalContext`` adds to it, and
``continue: false`` stops the turn. Qwen Code can do everything the governor asks for (``CAN``).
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

CAN = frozenset({Can.BLOCK, Can.CONTEXT, Can.COMMAND, Can.REFUSE, Can.OUTPUT, Can.STOP})


def active_savers() -> list[str]:
    """Token savers set up in Qwen Code itself (settings and extensions), read only."""
    blob = settings.setup_text(os.path.join(chats.home(), "settings.json")) + " "
    ext = os.path.join(chats.home(), "extensions")
    blob += " ".join(os.listdir(ext)).lower() if os.path.isdir(ext) else ""
    return [s for s in ("rtk", "caveman") if s in blob]


def rtk_status() -> str:
    if rtk.rtk_command() is None:
        return "off (rtk not found; install it from github.com/rtk-ai/rtk to use it)"
    if "rtk" in active_savers():
        return "off (RTK is set up in Qwen Code itself; remove that first so nothing runs twice)"
    return "on (compacts shell output, keeps file reads, diffs and failing tests verbatim)"


def session_start(payload: dict) -> dict | None:
    sid = payload.get("session_id") or ""
    ready = {"rtk": rtk_status().startswith("on")}
    modes.start_session(sid, payload.get("transcript_path") or "", ready)
    mcp = mcp_auto.at_start(payload.get("cwd") or os.getcwd(), chats.mcp_logs)
    note = "\n".join(n for n in (diagnostics.ready_note(), mcp) if n)
    return {"systemMessage": note} if note else None


def run_command(prompt: str, payload: dict | None = None) -> dict | None:
    """Answer a /tokenops:* command here, so it costs no model call: the report is the reason.

    Qwen Code 0.30 passes the prompt as typed (``/tokenops:doctor 30``); the command file's own
    first line (``TokenOps command: doctor 30``) is answered too.
    """
    first = prompt.strip().splitlines()[0] if prompt.strip() else ""
    prefix = next((p for p in chats.COMMANDS if first.startswith(p)), None)
    if prefix is None:
        return None
    import tokenops_cli

    payload = payload or {}
    caps.answering(payload.get("session_id") or "", payload.get("cwd") or "")

    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            tokenops_cli.main(shlex.split(first[len(prefix) :]))
    except SystemExit:
        pass
    return {"decision": "block", "reason": out.getvalue().rstrip() or "TokenOps: no output."}


def _event(kind: str, payload: dict, **fields) -> Event:
    path = payload.get("transcript_path") or ""
    return Event(
        kind,
        payload.get("session_id") or "",
        last=lambda: last_response(chats.read(path)[0]),
        calls=lambda: governor.session_calls(
            *(
                chats.read(p)[0]
                for p in [path, *chats.subagents(path, payload.get("session_id") or "")]
            )
        ),
        log=path,
        project=project_name(payload.get("cwd")),
        **fields,
    )


def user_prompt_submit(payload: dict, now: float | None = None) -> dict | None:
    prompt = payload.get("prompt") or ""
    answered = run_command(prompt, payload)
    if answered:
        return answered
    d = governor.handle(_event(governor.PROMPT, payload, prompt=prompt, now=now), CAN)
    return {"decision": "block", "reason": d.block} if d.block else None


def _command(payload: dict) -> str:
    if payload.get("tool_name") != chats.SHELL:
        return ""
    cmd = (payload.get("tool_input") or {}).get("command")
    return cmd if isinstance(cmd, str) else ""


def pre_tool_use(payload: dict) -> dict | None:
    command = _command(payload) if rtk_status().startswith("on") else ""
    d = governor.handle(_event(governor.BEFORE_TOOL, payload, command=command), CAN)
    if d.refuse:
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": d.refuse,
            }
        }
    if not d.command:
        return None
    # updatedInput replaces every argument, so the others are kept. No permissionDecision: the
    # user's own permission rules still decide whether the command runs.
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "updatedInput": {**(payload.get("tool_input") or {}), "command": d.command},
        }
    }


def post_tool_use(payload: dict) -> dict | None:
    response = payload.get("tool_response") or {}
    out = response.get("llmContent") if isinstance(response, dict) else response
    plain = isinstance(out, str)
    text = out if plain else json.dumps(out, default=str) if out else ""
    d = governor.handle(
        _event(
            governor.AFTER_TOOL,
            payload,
            tool=payload.get("tool_name") or "",
            tool_input=payload.get("tool_input") or {},
            tool_output=text,
            command=_command(payload),
        ),
        CAN if plain else CAN - {Can.OUTPUT},  # images and other parts are never replaced
    )
    special: dict = {}
    if d.output is not None:
        special["updatedToolOutput"] = {"llmContent": d.output}
    if d.context:
        special["additionalContext"] = d.context
    answer: dict = {}
    if special:
        answer["hookSpecificOutput"] = {"hookEventName": "PostToolUse", **special}
    if d.block:
        answer.update({"continue": False, "stopReason": d.block})
    return answer or None


HANDLERS = {
    "SessionStart": session_start,
    "UserPromptSubmit": user_prompt_submit,
    "PreToolUse": pre_tool_use,
    "PostToolUse": post_tool_use,
}
