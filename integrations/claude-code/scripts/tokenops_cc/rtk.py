"""Claude Code's tool hooks: smart RTK on Bash, the spend caps and the governor's tool policies on every tool.

When RTK's own hook is installed in Claude Code, smart RTK stays off so a command is never
rewritten twice.
"""

from __future__ import annotations

import json
from collections.abc import Callable

from tokenops_core import governor
from tokenops_core.governor import Can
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
    """Refuse the call at a spend cap; rewrite a Bash command to its RTK form when that is safe."""
    from .guard import CAN, event

    tool_input = payload.get("tool_input") or {}
    command = str(tool_input.get("command") or "")
    if payload.get("tool_name") != "Bash" or not _active():
        command = ""
    d = governor.handle(
        event(governor.BEFORE_TOOL, payload, command=command, powershell=False), CAN
    )  # Claude Code runs Bash, Git Bash on Windows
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
            "updatedInput": {**tool_input, "command": d.command},
        }
    }


#: Claude Code's default inline limit for a Bash result (setting ``bashOutputMaxChars``).
INLINE_CHARS = 30_000
#: How much of a result Claude Code shows the model once it has saved the rest to a file.
PREVIEW_CHARS = 2_000


def inline_chars(cwd: str | None = None) -> int:
    """How many characters of a Bash result Claude Code passes to the model inline.

    Past this, Claude Code saves the output to a file and the model gets a short preview, so a
    trim there changes nothing the model reads. The newest settings file that sets
    ``bashOutputMaxChars`` wins; Claude Code clamps it to 4,000-128,000.
    """
    value = None
    for f in savers.settings_files(cwd):
        v = savers.read(f).get("bashOutputMaxChars")
        if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0:
            value = int(v)
    return INLINE_CHARS if value is None else min(max(value, 4_000), 128_000)


def saved_to_file(payload: dict) -> bool:
    """Whether Claude Code replaced a Bash result with a file and a preview the model reads."""
    response = payload.get("tool_response")
    if payload.get("tool_name") != "Bash" or not isinstance(response, dict):
        return False
    if response.get("persistedOutputPath") or response.get("persistedOutputSize"):
        return True
    stdout = response.get("stdout")
    return isinstance(stdout, str) and len(stdout) >= inline_chars(payload.get("cwd"))


def _output(payload: dict) -> tuple[str, Callable[[str], object] | None]:
    """The text Claude reads from a tool, and how to put a shorter one back.

    ``updatedToolOutput`` must have the tool's own shape, so only shapes known here are rebuilt:
    Bash's ``stdout``, and the text of an MCP tool. Read is left whole: Claude Code numbers its
    lines from the start, so the tail of a trimmed file would carry wrong line numbers.

    A Bash result Claude Code saved to a file is not rebuilt either: the model reads only Claude
    Code's preview, so the governor sees that preview and no saving is counted.
    """
    response, tool = payload.get("tool_response"), payload.get("tool_name") or ""
    if tool == "Bash" and isinstance(response, dict) and isinstance(response.get("stdout"), str):
        if saved_to_file(payload):
            return response["stdout"][:PREVIEW_CHARS], None
        if not response.get("isImage"):
            return response["stdout"], lambda text: {**response, "stdout": text}
    if tool.startswith("mcp__"):
        if isinstance(response, str):
            return response, lambda text: text
        if (
            isinstance(response, list)
            and len(response) == 1
            and isinstance(response[0], dict)
            and isinstance(response[0].get("text"), str)
        ):
            return response[0]["text"], lambda text: [{**response[0], "text": text}]
    text = response if isinstance(response, str) else json.dumps(response, default=str)
    return text or "", None


def post_tool_use(payload: dict) -> dict | None:
    """Remember failed test runs for RTK; run the governor's tool policies on the result."""
    from .guard import CAN, event

    text, rebuild = _output(payload)
    bash = payload.get("tool_name") == "Bash"
    d = governor.handle(
        event(
            governor.AFTER_TOOL,
            payload,
            tool=payload.get("tool_name") or "",
            tool_input=payload.get("tool_input") or {},
            tool_output=text,
            command=str((payload.get("tool_input") or {}).get("command") or "") if bash else "",
        ),
        CAN | {Can.OUTPUT} if rebuild else CAN,
    )
    answer: dict = {}
    special: dict = {}
    if d.output is not None and rebuild:
        special["updatedToolOutput"] = rebuild(d.output)
    if d.context:
        special["additionalContext"] = d.context
    if special:
        answer["hookSpecificOutput"] = {"hookEventName": "PostToolUse", **special}
    if d.block:
        answer.update({"continue": False, "stopReason": d.block})
    return answer or None
