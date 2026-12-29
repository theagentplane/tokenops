"""Read Qwen Code chat logs (``~/.qwen/projects/<project>/chats/<session id>.jsonl``).

One JSON record per line with ``type``, ``uuid``, ``timestamp`` (ISO 8601) and ``cwd``. Qwen Code is
a Gemini CLI fork, so messages keep Gemini's ``parts``, but the records are its own: ``user`` is a
typed prompt, ``assistant`` one model call with ``model`` and ``usageMetadata``, ``tool_result`` what
the model read, and ``system`` Qwen Code's own context. Subagents write the same records, marked
``isSidechain``, under ``subagents/``. ``promptTokenCount`` includes cached tokens.
Output is ``totalTokenCount`` minus the prompt, because OpenAI-style providers already count
reasoning inside ``candidatesTokenCount`` and Gemini-style ones do not.
"""

from __future__ import annotations

import glob
import itertools
import json
import os
import time

from tokenops_core import overhead
from tokenops_core.calls import Prompt, rank
from tokenops_core.rtk import RTK_CMD
from tokenops_core.sessions import Typed, Used, epoch, project_name, prompts

SHELL = "run_shell_command"
#: The /tokenops:* commands are answered by the hook; they are not typed prompts.
COMMANDS = ("/tokenops:", "TokenOps command:")


def home() -> str:
    return os.environ.get("QWEN_HOME") or os.path.join(os.path.expanduser("~"), ".qwen")


def runtime() -> str:
    """Where sessions are written: ``$QWEN_RUNTIME_DIR`` moves them out of Qwen Code's home."""
    return os.environ.get("QWEN_RUNTIME_DIR") or home()


def usage(u: dict) -> dict:
    prompt = u.get("promptTokenCount") or 0
    cached = u.get("cachedContentTokenCount") or 0
    out = (u.get("candidatesTokenCount") or 0) + (u.get("thoughtsTokenCount") or 0)
    if u.get("totalTokenCount"):
        out = max(0, u["totalTokenCount"] - prompt)
    return {
        "input_tokens": max(0, prompt - cached),
        "cache_read_input_tokens": cached,
        "output_tokens": out,
    }


def _parts(record: dict) -> list[dict]:
    parts = (record.get("message") or {}).get("parts")
    return [p for p in parts if isinstance(p, dict)] if isinstance(parts, list) else []


def read(path: str) -> tuple[list, tuple[int, int], str]:
    """(events in log order, (tool output chars, chars from RTK-able commands), cwd)."""
    events: list = []
    shell: dict[str, str] = {}
    tool = rtk = 0
    cwd = ""
    try:
        f = open(path, encoding="utf-8", errors="ignore")
    except OSError:
        return [], (0, 0), ""
    with f:
        for raw in f:
            try:
                o = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(o, dict):
                continue
            kind, at = o.get("type"), epoch(o.get("timestamp"))
            sub = bool(o.get("isSidechain") or o.get("agentId"))
            cwd = cwd or o.get("cwd") or ""
            if kind == "user" and not sub and o.get("provenance", "real_user") == "real_user":
                text = " ".join(" ".join(str(p.get("text") or "") for p in _parts(o)).split())
                if text and not text.startswith(("<", *COMMANDS)):
                    events.append(Typed(at, text))
            elif kind == "assistant":
                for p in _parts(o):
                    call = p.get("functionCall") or {}
                    if call.get("name") == SHELL:
                        shell[call.get("id") or ""] = str((call.get("args") or {}).get("command"))
                if o.get("usageMetadata"):
                    uid = o.get("uuid") or f"{path}:{len(events)}"
                    used = usage(o["usageMetadata"])
                    events.append(Used(at, uid, o.get("model") or "", used, sub))
            elif kind == "tool_result":
                for p in _parts(o):
                    r = p.get("functionResponse") or {}
                    n = len(str((r.get("response") or {}).get("output") or ""))
                    tool += n
                    rtk += n if RTK_CMD.match(shell.get(r.get("id") or "", "")) else 0
    return events, (tool, rtk), cwd


def files() -> list[str]:
    """Every session log, subagents' own included (their calls count, not as your prompts)."""
    base = os.path.join(runtime(), "projects", "*")
    return glob.glob(os.path.join(base, "chats", "*.jsonl")) + glob.glob(
        os.path.join(base, "subagents", "*", "*.jsonl")
    )


def subagents(path: str, session_id: str) -> list[str]:
    """The logs of a session's subagents: ``subagents/<session id>/agent-*.jsonl`` beside
    ``chats``."""
    if not path or not session_id:
        return []
    project = os.path.dirname(os.path.dirname(path))
    return glob.glob(os.path.join(glob.escape(project), "subagents", session_id, "*.jsonl"))


def _folder(path: str) -> str:
    """Where a session ran, from the first records of its log, or ''."""
    try:
        with open(path, encoding="utf-8", errors="ignore") as f:
            for raw in itertools.islice(f, 5):
                o = json.loads(raw)
                cwd = o.get("cwd")
                if cwd:
                    return str(cwd)
    except (OSError, ValueError, AttributeError):
        pass
    return ""


def mcp_logs(since: float, project: str) -> list[str]:
    """Session logs written since ``since`` that ran in ``project`` ('' for all), for the ``mcp``
    saver."""
    return overhead.in_project(overhead.written_since(files(), since), project, _folder)


def find(days: int = 7, top: int = 3) -> tuple[list[Prompt], list[Prompt], int, int]:
    cutoff = time.time() - days * 86400
    seen: set[str] = set()
    out: list[Prompt] = []
    tool = rtk = 0
    for path in sorted((p for p in files() if os.path.getmtime(p) >= cutoff), key=os.path.getmtime):
        events, (t, r), cwd = read(path)
        tool += t
        rtk += r
        out += prompts(events, path, project_name(cwd), seen)
    worst, all_prompts = rank(out, cutoff, top)
    return worst, all_prompts, tool, rtk
