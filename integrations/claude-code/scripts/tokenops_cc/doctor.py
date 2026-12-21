"""Why am I hitting my limit? Claude Code's half: read the transcripts, then the core's report.

Prompts and their calls come from ``prompts.find``; tool output and the Claude Code version from
one more pass over the transcripts. ``tokenops_core.doctor`` builds and renders the report, so
the break share in the headline and in "Where your usage goes" is the same number.
"""

from __future__ import annotations

import glob
import json
import os
import re
import time
from collections import Counter
from dataclasses import dataclass, field

from tokenops_core import overhead
from tokenops_core.doctor import Diagnosis, build, render, share_line
from tokenops_core.overhead import Start

from . import savers
from .prompts import find

RTK_CMD = re.compile(
    r"^\s*(git|ls|cat|head|tail|grep|rg|find|tree|wc|pytest|python3? -m pytest|npm|npx|pnpm|yarn|"
    r"bun|cargo|go (test|build)|tsc|eslint|jest|vitest|make|docker|kubectl|curl)\b"
)

__all__ = ["Diagnosis", "diagnose", "render", "share_line"]


READ_TOOLS = {"Read"}
EDIT_TOOLS = {"Edit", "MultiEdit", "Write", "NotebookEdit"}


@dataclass
class ToolScan:
    """What one pass over the transcripts found about tools."""

    chars: int = 0  # tool output characters
    rtk_chars: int = 0  # ... from RTK-compactable shell commands
    version: tuple[int, ...] | None = None  # newest Claude Code version
    calls: Counter = field(default_factory=Counter)  # tool name: calls
    rereads: int = 0  # reads of a file already read in the session, unchanged since
    reread_chars: int = 0
    starts: list[Start] = field(default_factory=list)  # what each session loaded
    servers: set[str] = field(default_factory=set)  # MCP servers called (``overhead.key``)
    skills: set[str] = field(default_factory=set)  # skills used, by the Skill tool or a command


_MCP = re.compile(r"mcp__(.+?)__")
#: MCP servers the Claude apps add to every session, which /mcp cannot turn off.
APP_SERVERS = re.compile(
    r"^(ccd_.*|ide|claude_vscode|claude_code_remote|hearthbot|mcp_registry|scheduled_tasks|"
    r"terminal|visualize)$"  # as ``overhead.key`` spells them
)


def _server(start: Start, name: str, chars: int, part: str) -> None:
    start.parts[part] = start.parts.get(part, 0) + chars
    k = overhead.key(name)
    if not APP_SERVERS.match(k):
        start.servers[k] = start.servers.get(k, 0) + chars
        start.raw.setdefault(k, set()).add(name)


_NAMED = re.compile(r'This connector is named "([^"]+)"')
_COMMAND = re.compile(r"<command-name>/?([^<\s]+)</command-name>")


def _attachment(a: dict, start: Start, early: bool) -> None:
    """Add what one attachment loaded to the session's ``start``. ``early``: before the first
    reply, when the system prompt, skill and subagent lists are the session's own start."""
    kind = a.get("type")
    names = a.get("addedNames") or []
    if kind == "deferred_tools_delta":
        for name, line in zip(names, a.get("addedLines") or []):
            m = _MCP.match(str(name))
            if m:
                _server(start, m[1], len(str(line)), "mcp_names")
                start.names.setdefault(overhead.key(m[1]), m[1])
    elif kind == "mcp_instructions_delta":
        for name, block in zip(names, a.get("addedBlocks") or []):
            _server(start, str(name), len(str(block)), "mcp_instructions")
            # the name the agent shows; a connector added by id names itself in its instructions
            named = _NAMED.search(str(block))
            start.names[overhead.key(str(name))] = named[1] if named else str(name)
    elif not early:
        return
    elif kind == "skill_listing" and "skills" not in start.parts:
        content = str(a.get("content") or "")
        start.parts["skills"] = len(content)
        lines = content.splitlines()
        for name in a.get("names") or []:
            line = next((x for x in lines if x.startswith(f"- {name}:")), "")
            start.skills[str(name)] = len(line)
    elif kind == "agent_listing_delta":
        added = sum(len(str(x)) for x in a.get("addedLines") or [])
        start.parts["agents"] = start.parts.get("agents", 0) + added
    elif kind == "prompt_snapshot" and "system" not in start.parts:
        start.parts["system"] = len(json.dumps(a.get("systemPrompt") or ""))


def _scan_tools(path: str, seen: set[str], scan: ToolScan) -> None:
    """Add one transcript to ``scan``.

    ``seen`` holds tool_use ids already counted in another file (forked sessions copy them).
    """
    bash: dict[str, str] = {}
    reads: dict[str, tuple] = {}  # tool_use id: (file, offset, limit)
    done: set[tuple] = set()  # reads whose result is in the context and still current
    total = rtk = 0
    version = None
    start = Start(path)
    early = True  # no reply yet
    with open(path, encoding="utf-8", errors="ignore") as f:
        for raw in f:
            try:
                o = json.loads(raw)
            except ValueError:
                continue
            m = re.match(r"(\d+)\.(\d+)\.(\d+)", o.get("version") or "")
            if m:
                version = max(version or (0,), tuple(int(x) for x in m.groups()))
            if o.get("type") == "assistant":
                early = False
            if isinstance(o.get("attachment"), dict):
                _attachment(o["attachment"], start, early)
            if o.get("isCompactSummary"):
                done.clear()  # after compacting, earlier reads are gone from the context
            content = (o.get("message") or {}).get("content")
            if o.get("type") == "user":
                typed = content if isinstance(content, str) else json.dumps(content or "")
                scan.skills.update(_COMMAND.findall(typed))
            for b in content if isinstance(content, list) else []:
                if not isinstance(b, dict):
                    continue
                if b.get("type") == "tool_use":
                    name, args, tid = b.get("name") or "", b.get("input") or {}, b.get("id", "")
                    if tid not in seen:
                        scan.calls[name] += 1
                    m = _MCP.match(name)
                    if m:
                        scan.servers.add(overhead.key(m[1]))
                    elif name == "Skill" and args.get("skill"):
                        scan.skills.add(str(args["skill"]))
                    if name == "Bash":
                        bash[tid] = str(args.get("command", ""))
                    elif name in READ_TOOLS and args.get("file_path"):
                        reads[tid] = (args["file_path"], args.get("offset"), args.get("limit"))
                    elif name in EDIT_TOOLS:
                        changed = args.get("file_path") or args.get("notebook_path")
                        done = {r for r in done if r[0] != changed}
                elif b.get("type") == "tool_result":
                    tid = b.get("tool_use_id", "")
                    if tid in seen:
                        continue
                    seen.add(tid)
                    c = b.get("content")
                    n = (
                        len(c)
                        if isinstance(c, str)
                        else sum(len(x.get("text", "")) for x in c or [] if isinstance(x, dict))
                    )
                    total += n
                    if RTK_CMD.match(bash.get(tid, "")):
                        rtk += n
                    key = reads.get(tid)
                    if key and not b.get("is_error"):
                        if key in done:
                            scan.rereads += 1
                            scan.reread_chars += n
                        done.add(key)
    scan.chars += total
    scan.rtk_chars += rtk
    if start.parts or start.servers:
        scan.starts.append(start)
    if version and (scan.version is None or version > scan.version):
        scan.version = version


def diagnose(projects_dir: str, days: int = 7, cwd: str | None = None, top: int = 3) -> Diagnosis:
    worst, prompts = find(projects_dir, days, top)
    cutoff = time.time() - days * 86400
    scan = ToolScan()
    seen: set[str] = set()
    for path in sorted(glob.glob(os.path.join(projects_dir, "*", "*.jsonl")), key=os.path.getmtime):
        if os.path.getmtime(path) < cutoff:
            continue
        _scan_tools(path, seen, scan)
    return build(
        days,
        worst,
        prompts,
        scan.chars,
        scan.rtk_chars,
        scan.version,
        savers.detect(cwd),
        tool_calls=dict(scan.calls),
        rereads=(scan.rereads, scan.reread_chars),
        starts=scan.starts,
        called=(scan.servers, scan.skills),
    )
