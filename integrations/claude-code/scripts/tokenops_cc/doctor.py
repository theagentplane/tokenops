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

from tokenops_core.doctor import Diagnosis, build, render, share_line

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


def _scan_tools(path: str, seen: set[str], scan: ToolScan) -> None:
    """Add one transcript to ``scan``.

    ``seen`` holds tool_use ids already counted in another file (forked sessions copy them).
    """
    bash: dict[str, str] = {}
    reads: dict[str, tuple] = {}  # tool_use id: (file, offset, limit)
    done: set[tuple] = set()  # reads whose result is in the context and still current
    total = rtk = 0
    version = None
    with open(path, encoding="utf-8", errors="ignore") as f:
        for raw in f:
            try:
                o = json.loads(raw)
            except ValueError:
                continue
            m = re.match(r"(\d+)\.(\d+)\.(\d+)", o.get("version") or "")
            if m:
                version = max(version or (0,), tuple(int(x) for x in m.groups()))
            if o.get("isCompactSummary"):
                done.clear()  # after compacting, earlier reads are gone from the context
            content = (o.get("message") or {}).get("content")
            for b in content if isinstance(content, list) else []:
                if not isinstance(b, dict):
                    continue
                if b.get("type") == "tool_use":
                    name, args, tid = b.get("name") or "", b.get("input") or {}, b.get("id", "")
                    if tid not in seen:
                        scan.calls[name] += 1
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
    )
