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

from tokenops_core.doctor import Diagnosis, build, render, share_line

from . import savers
from .prompts import find

RTK_CMD = re.compile(
    r"^\s*(git|ls|cat|head|tail|grep|rg|find|tree|wc|pytest|python3? -m pytest|npm|npx|pnpm|yarn|"
    r"bun|cargo|go (test|build)|tsc|eslint|jest|vitest|make|docker|kubectl|curl)\b"
)

__all__ = ["Diagnosis", "diagnose", "render", "share_line"]


def _scan_tools(path: str, seen: set[str]) -> tuple[int, int, tuple[int, ...] | None]:
    """Tool output chars, the part from RTK-compactable shell commands, newest Claude Code version.

    ``seen`` holds tool_use ids already counted in another file (forked sessions copy them).
    """
    bash: dict[str, str] = {}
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
            content = (o.get("message") or {}).get("content")
            for b in content if isinstance(content, list) else []:
                if not isinstance(b, dict):
                    continue
                if b.get("type") == "tool_use" and b.get("name") == "Bash":
                    bash[b.get("id", "")] = str((b.get("input") or {}).get("command", ""))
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
                    if RTK_CMD.match(bash.get(b.get("tool_use_id", ""), "")):
                        rtk += n
    return total, rtk, version


def diagnose(projects_dir: str, days: int = 7, cwd: str | None = None, top: int = 3) -> Diagnosis:
    worst, prompts = find(projects_dir, days, top)
    cutoff = time.time() - days * 86400
    tool_chars = rtk_chars = 0
    version = None
    seen: set[str] = set()
    for path in sorted(glob.glob(os.path.join(projects_dir, "*", "*.jsonl")), key=os.path.getmtime):
        if os.path.getmtime(path) < cutoff:
            continue
        n, k, v = _scan_tools(path, seen)
        tool_chars += n
        rtk_chars += k
        if v and (version is None or v > version):
            version = v
    return build(days, worst, prompts, tool_chars, rtk_chars, version, savers.detect(cwd))
