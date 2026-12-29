"""Antigravity hook handlers: the /tokenops:* commands and the adapter to the governor.

agy sends camelCase JSON: ``conversationId``, ``transcriptPath``, ``lastUserInput`` and, per
event, ``invocationNum`` (``PreInvocation``, 0 for a turn's first model call) or ``toolCall``
{name, args} and ``error`` (``PreToolUse``, ``PostToolUse``). Output is parsed strictly: a
``PreInvocation`` result is only ``injectSteps`` and ``terminationBehavior``; ``PreToolUse``
``overwrite`` is merged over the tool's arguments and ``decision: "deny"`` with a ``reason``
refuses the call. ``PostToolUse`` gets no tool output, so the
governor's tool policies cannot judge it (``CAN``): agy gets the resume guard, the spend caps
and smart RTK.
"""

from __future__ import annotations

import contextlib
import io
import os
import re
import shlex

from tokenops_core import caps, governor, layout, mcp_auto, modes, rtk
from tokenops_core.governor import Can, Event
from tokenops_core.sessions import last_response

from . import transcripts

COMMANDS = ("doctor", "saver", "saver-eval", "prices", "send-diagnostics")


def active_savers() -> list[str]:
    """Token savers already installed as agy plugins, read only."""
    plugins = os.path.join(transcripts.gemini(), "config", "plugins")
    names = " ".join(os.listdir(plugins)).lower() if os.path.isdir(plugins) else ""
    return [s for s in ("rtk", "caveman") if s in names]


def rtk_status() -> str:
    if rtk.rtk_command() is None:
        return "off (rtk not found; install it from github.com/rtk-ai/rtk to use it)"
    if "rtk" in active_savers():
        return "off (an RTK plugin is installed in Antigravity; remove it so nothing runs twice)"
    return "on (compacts shell output, keeps file reads, diffs and failing tests verbatim)"


def _show(text: str, markdown: bool = False) -> dict:
    """Show the report and end the turn before any model call.

    Text is injected as a ``userMessage``: agy's terminal screen renders it in full, and it stays in
    the conversation, so a later prompt carries it as context. Markdown goes in a system message's
    ``user_markdown``, which the App and IDE render and the model never reads (agy's hook docs). An
    ``errorMessage`` shows in red as an error.
    """
    step: dict = {"userMessage": text}
    if markdown:
        step = {"systemMessage": {"systemMessage": "", "metadata": {"user_markdown": text}}}
    return {"injectSteps": [step], "terminationBehavior": "terminate"}


def report_format(transcript: str) -> str:
    """Markdown in the App and IDE; boxed text in the CLI, whose screen is monospace and shows nothing
    for ``user_markdown`` (agy 1.6.1). They differ by where the transcript is; plain when that is
    unknown. ``TOKENOPS_AGY_REPORT=markdown|text|plain|ansi`` overrides it."""
    forced = os.environ.get("TOKENOPS_AGY_REPORT", "").lower()
    if forced in layout.FORMATS:
        return forced
    parts = re.split(r"[\\/]", transcript)
    if "antigravity" in parts or "antigravity-ide" in parts:
        return "markdown"
    return "text" if "antigravity-cli" in parts else "plain"


def run_command(text: str, transcript: str = "", payload: dict | None = None) -> dict | None:
    """Answer /tokenops:doctor, :saver and :prices here, so they cost no model call.

    agy names a plugin's skill ``<plugin>:<skill>``, so the menu shows ``/tokenops:doctor``. The older
    spellings ``/tokenops-doctor`` and ``/tokenops:tokenops-doctor`` are answered too.
    """
    words = (transcripts.typed(text) or text).strip().split(None, 1)
    head = words[0] if words else ""
    for prefix in ("/tokenops:tokenops-", "/tokenops:", "/tokenops-"):
        if head.startswith(prefix):
            name = head[len(prefix) :]
            break
    else:
        name = head[1:] if head.startswith("/") and ours(head[1:], text) else ""
    if name not in COMMANDS:
        return None
    import tokenops_cli

    payload = payload or {}
    caps.answering(payload.get("conversationId") or "", _project(payload))

    args = shlex.split(words[1] if len(words) > 1 else "")
    markdown = False
    if name == "doctor" and not any(a.startswith(("--format", "--color")) for a in args):
        fmt = report_format(transcript)
        markdown = fmt == "markdown"
        args += ["--format", fmt]
    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            tokenops_cli.main([name, *args])
    except SystemExit:
        pass
    return _show(out.getvalue().rstrip() or "TokenOps: no output.", markdown)


def ours(name: str, text: str) -> bool:
    """Is a bare ``/<name>`` our skill? The Antigravity App and IDE send a picked plugin skill as
    ``/doctor``, not ``/tokenops:doctor``. Their message names the skill file it resolved to; else,
    claim it only when no other installed plugin ships a skill of that name."""
    if name not in COMMANDS:
        return False
    m = re.search(r"[\\/]plugins[\\/]([^\\/]+)[\\/]skills[\\/]" + re.escape(name) + r"[\\/]", text)
    if m:
        return m.group(1).lower() == "tokenops"
    plugins = os.path.join(transcripts.gemini(), "config", "plugins")
    try:
        others = [p for p in os.listdir(plugins) if p.lower() != "tokenops"]
    except OSError:
        others = []
    return not any(os.path.isdir(os.path.join(plugins, p, "skills", name)) for p in others)


def session_start(payload: dict) -> dict | None:
    sid = payload.get("conversationId") or ""
    ready = {"rtk": rtk_status().startswith("on")}
    modes.start_session(sid, payload.get("transcriptPath") or "", ready)
    # agy shows nothing from this hook, so the next TokenOps command says it; its switch covers
    # every project and the payload names none, hence the home folder
    mcp_auto.at_start(os.path.expanduser("~"), transcripts.mcp_logs, shown=False)
    return None


CAN = frozenset({Can.BLOCK, Can.COMMAND, Can.REFUSE})


def _project(payload: dict) -> str:
    """The workspace folder's name: agy's payload has no folder, its prompt history does."""
    if not any(c.get("project") for c in caps.load()) and "lastUserInput" not in payload:
        return ""  # no cap needs it: do not read the history on every tool call
    return transcripts.workspaces().get(payload.get("conversationId") or "", "")


def _event(kind: str, payload: dict, **fields) -> Event:
    path = payload.get("transcriptPath") or ""
    events = (lambda: transcripts.read(path)[0]) if path and os.path.exists(path) else (lambda: [])
    return Event(
        kind,
        payload.get("conversationId") or "",
        last=lambda: last_response(events()),
        calls=lambda: governor.session_calls(events()),
        log=path,
        project=_project(payload),
        **fields,
    )


def pre_invocation(payload: dict, now: float | None = None) -> dict | None:
    if payload.get("invocationNum"):
        return None  # a follow-up call inside the turn
    answered = run_command(
        payload.get("lastUserInput") or "", payload.get("transcriptPath") or "", payload
    )
    if answered:
        return answered
    prompt = payload.get("lastUserInput") or ""
    d = governor.handle(_event(governor.PROMPT, payload, prompt=prompt, now=now), CAN)
    if not d.block:
        return None
    return {
        "injectSteps": [{"errorMessage": {"userMessage": d.block}}],
        "terminationBehavior": "terminate",
    }


def _command(payload: dict) -> str:
    call = payload.get("toolCall") or {}
    if call.get("name") != transcripts.SHELL:
        return ""
    cmd = (call.get("args") or {}).get("CommandLine")
    return cmd if isinstance(cmd, str) else ""


def pre_tool_use(payload: dict) -> dict | None:
    command = _command(payload) if rtk_status().startswith("on") else ""
    d = governor.handle(_event(governor.BEFORE_TOOL, payload, command=command), CAN)
    if d.refuse:
        return {"decision": "deny", "reason": d.refuse}
    return {"overwrite": {"CommandLine": d.command}} if d.command else None  # agy still asks


def post_tool_use(payload: dict) -> None:
    command = _command(payload)
    if command:  # agy does not pass the output; a failed command reports an error
        rtk.after(
            payload.get("conversationId") or "", command, "FAILED" if payload.get("error") else ""
        )


HANDLERS = {
    "SessionStart": session_start,
    "PreInvocation": pre_invocation,
    "PreToolUse": pre_tool_use,
    "PostToolUse": post_tool_use,
}
