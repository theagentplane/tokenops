"""Codex hook handlers: the adapter from Codex's hooks to the governor.

Codex sends ``session_id``, ``transcript_path`` (the rollout file), ``cwd`` and, per event,
``prompt`` or ``tool_name`` / ``tool_input`` / ``tool_response``. A held prompt is
``{"decision": "block", "reason": ...}``; a rewritten shell command is ``permissionDecision:
"allow"`` with ``updatedInput`` (Codex accepts ``updatedInput`` only with an allow), and a refused
tool call is ``permissionDecision: "deny"`` with ``permissionDecisionReason``. On
``PostToolUse``, ``decision: "block"`` replaces the result the model reads with the ``reason``,
``additionalContext`` is added to it and ``continue: false`` stops the turn, so Codex can do
everything the governor asks for (``CAN``). Not for a command run by a script, though, where only
``additionalContext`` works as meant (``CAN_IN_SCRIPT``).
"""

from __future__ import annotations

import json
import os
import time

from tokenops_core import diagnostics, governor, mcp_auto, modes, rtk, settings
from tokenops_core.governor import Can, Event
from tokenops_core.sessions import last_response, project_name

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


def _windows() -> bool:
    return os.name == "nt"


def rtk_status() -> str:
    if _windows():
        # RTK 1.2.0 exits with an error as Codex's sandbox user (CodexSandboxOffline), even with
        # HOME set, so a rewritten command would not run at all.
        return (
            "off (on Windows, Codex runs commands as a separate user where RTK cannot find "
            "its settings)"
        )
    if rtk.rtk_command() is None:
        return "off (rtk not found; install it from github.com/rtk-ai/rtk to use it)"
    if "rtk" in active_savers():
        return "off (RTK is set up in Codex itself; remove that first so nothing runs twice)"
    return "on (compacts shell output, keeps file reads, diffs and failing tests verbatim)"


#: Codex's SessionStart hook may still be running in a session this young.
GRACE = 60


def silent_note(now: float | None = None) -> str:
    """Why saver mode did nothing in the newest Codex session, or ''.

    Codex runs a plugin's hooks only once the user has trusted them, and asks again whenever the
    plugin's files change (each update), recording the hooks as run either way. So a session that
    began after saver mode was first turned on, but has no state from our SessionStart hook, means
    Codex skipped the hooks. Later settings changes, even off and on again, do not matter:
    SessionStart leaves its mark while saver mode is off too.
    """
    latest = rollout.latest_session()
    since = settings.saver_since(settings.load_config())
    now = time.time() if now is None else now
    if latest is None or since is None or not since < latest[1] < now - GRACE:
        return ""
    if settings.load_session(latest[0]):
        return ""
    return (
        "Warning: Codex did not run the TokenOps hooks in your last session, so saver mode did "
        "nothing there. Codex runs plugin hooks only after you trust them, and asks again after "
        "each plugin update. In VS Code or the Codex app: Settings > Hooks, then trust TokenOps. "
        "In the Codex terminal: /hooks. Then start a new chat."
    )


def session_start(payload: dict) -> dict | None:
    sid = payload.get("session_id") or ""
    ready = {"rtk": rtk_status().startswith("on")}
    modes.start_session(sid, payload.get("transcript_path") or "", ready)
    if sid and settings.load_config().get("saver_on_at") and not settings.load_session(sid):
        settings.save_session(sid, {"hooks_ran": True})  # for ``silent_note``: saver mode is off
    mcp = mcp_auto.at_start(payload.get("cwd") or os.getcwd(), rollout.mcp_logs)
    note = "\n".join(n for n in (diagnostics.ready_note(), mcp) if n)
    return {"systemMessage": note} if note else None


CAN = frozenset({Can.BLOCK, Can.CONTEXT, Can.COMMAND, Can.REFUSE, Can.OUTPUT, Can.STOP})
#: Codex often runs commands from a small script (its ``exec`` tool). There ``decision: "block"``
#: throws in the script, so its later commands never run, and ``continue: false`` is ignored.
CAN_IN_SCRIPT = CAN - {Can.OUTPUT, Can.STOP}


def _in_script(payload: dict) -> bool:
    """Whether a script ran this command: Codex then makes the call's id itself, ``exec-<uuid>``."""
    return str(payload.get("tool_use_id") or "").startswith("exec-")


#: On a ChatGPT plan the cache often outlives OpenAI's 30-minute minimum. It was whole after 75
#: minutes in our test. In users' reports, breaks of 30 minutes to 2 hours lost it in 2 of 14, 7 of
#: 19 and 35 of 225 cases, and longer ones mostly did (openai/codex issues 70463, 70700; Dec 2026).
PLAN_HOLD_AFTER = 2 * 3600


def _last(path: str) -> dict | None:
    """The newest response, for the resume guard."""
    last = last_response(rollout.read(path)[0]) if path else None
    if last and rollout.on_plan(path):
        last["hold_after"] = max(PLAN_HOLD_AFTER, last["ttl"])
    return last


def _event(kind: str, payload: dict, **fields) -> Event:
    path = payload.get("transcript_path") or ""
    return Event(
        kind,
        payload.get("session_id") or "",
        last=lambda: _last(path),
        calls=lambda: governor.session_calls(*rollout.family_events(path)),
        owner=lambda: rollout.root(path),
        log=path,
        project=project_name(payload.get("cwd")),
        model=payload.get("model") or "",
        **fields,
    )


def user_prompt_submit(payload: dict, now: float | None = None) -> dict | None:
    d = governor.handle(
        _event(governor.PROMPT, payload, prompt=payload.get("prompt") or "", now=now), CAN
    )
    return {"decision": "block", "reason": d.block} if d.block else None


def _command(payload: dict) -> str:
    if payload.get("tool_name") not in SHELL_TOOLS:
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
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "allow",
            "updatedInput": {**(payload.get("tool_input") or {}), "command": d.command},
        }
    }


def post_tool_use(payload: dict) -> dict | None:
    response = payload.get("tool_response")
    text = response if isinstance(response, str) else json.dumps(response) if response else ""
    d = governor.handle(
        _event(
            governor.AFTER_TOOL,
            payload,
            tool=payload.get("tool_name") or "",
            tool_input=payload.get("tool_input") or {},
            command=_command(payload),
            tool_output=text,
        ),
        CAN_IN_SCRIPT if _in_script(payload) else CAN,
    )
    answer: dict = {}
    if d.output is not None:
        answer.update(decision="block", reason=d.output)
    if d.context:
        answer["hookSpecificOutput"] = {
            "hookEventName": "PostToolUse",
            "additionalContext": d.context,
        }
    if d.block:
        answer.update({"continue": False, "stopReason": d.block})
    return answer or None


HANDLERS = {
    "SessionStart": session_start,
    "UserPromptSubmit": user_prompt_submit,
    "PreToolUse": pre_tool_use,
    "PostToolUse": post_tool_use,
}
