"""Throwaway homes, agents and logs for the MCP saver's tests. No test touches a real agent."""

from __future__ import annotations

import dataclasses
import json
import os
import pathlib
import subprocess
import sys
import time
from types import SimpleNamespace

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "integrations" / "core"))

from tokenops_core import mcp_auto, overhead, settings, surface  # noqa: E402

DAY = 86400
FILES = {
    "codex": ("~/.codex/config.toml#toml", "{cwd}/.codex/config.toml#toml"),
    "gemini": ("~/.gemini/settings.json#mcpServers", "{cwd}/.gemini/settings.json#mcpServers"),
    "qwen": ("~/.qwen/settings.json#mcpServers", "{cwd}/.qwen/settings.json#mcpServers"),
    "copilot": ("~/.copilot/mcp-config.json#mcpServers",),
    "antigravity": ("~/.gemini/config/mcp_config.json#mcpServers",),
    "opencode": (
        "~/.config/opencode/opencode.json#mcp.servers",
        "~/.config/opencode/opencode.json#mcp",
        "{cwd}/opencode.json#mcp.servers",
        "{cwd}/opencode.json#mcp",
    ),
}


def agent(switch: str, deferred: bool = True, **kw) -> None:
    """Run as the agent with this switch."""
    surface.use(
        dataclasses.replace(
            surface.CLAUDE_CODE,
            name=switch.title(),
            slug="claude-code" if switch == "claude" else switch,
            mcp_switch=switch,
            mcp_files=FILES.get(switch, ()),
            mcp_deferred=deferred,
            **kw,
        )
    )


def write(path: pathlib.Path, data: object, days_old: float = 30) -> pathlib.Path:
    """A config file last changed ``days_old`` ago, so its servers are not new."""
    path.parent.mkdir(parents=True, exist_ok=True)
    text = data if isinstance(data, str) else json.dumps(data, indent=2) + "\n"
    path.write_text(text, encoding="utf-8", newline="")
    at = time.time() - days_old * DAY
    os.utime(path, (at, at))
    return path


def read(path: pathlib.Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def deny(*names: str) -> list[dict]:
    return [{"serverName": n} for n in names]


def starts(
    server: str, failed: int, worked: int = 0, why: str = "ECONNREFUSED", days_old: float = 0
) -> None:
    """Claude Code's start files for a server: ``worked`` good ones, then ``failed`` bad ones."""
    folder = pathlib.Path(mcp_auto.mcp_failures._root()) / "C--proj" / f"mcp-logs-{server}"
    folder.mkdir(parents=True, exist_ok=True)
    n = failed + worked
    for i in range(n):
        at = time.time() - days_old * DAY - (n - i) * 60
        name = time.strftime("%Y-%m-%dT%H-%M-%S", time.gmtime(at)) + f"-{i:03d}Z.jsonl"
        end = (
            {"debug": "Successfully connected (transport: sse) in 9ms"}
            if i < worked
            else {"debug": f"HTTP connection failed after 9ms: {why}"}
        )
        lines = [{"debug": "Starting connection with timeout of 30000ms"}, end]
        (folder / name).write_text("\n".join(map(json.dumps, lines)), encoding="utf-8")


def diagnose(*unused: str, aliases: dict[str, tuple[str, ...]] | None = None):
    """A doctor that finds these logged servers unused."""
    found = [overhead.Unused("server", n, 3, 500, 0.5, (aliases or {}).get(n, ())) for n in unused]
    return lambda days, top: SimpleNamespace(unused=found, unused_config=[], unused_files={})


def saver_on(**config: object) -> None:
    settings.save_config({"saver": True, "savers": {"mcp": "on"}, **config})


def known_for(days: float, *servers: str) -> None:
    """TokenOps first saw these servers ``days`` ago."""
    data = settings.read_json(mcp_auto.SCAN)
    seen = data.setdefault("seen", {})
    seen.update({overhead.key(s): time.time() - days * DAY for s in servers})
    settings.write_json(mcp_auto.SCAN, data)


def trust(home: pathlib.Path, *folders: pathlib.Path) -> None:
    """Gemini CLI reads a project's settings only in a trusted folder."""
    write(home / ".gemini" / "trustedFolders.json", {str(f): "TRUST_FOLDER" for f in folders})


def git(folder: pathlib.Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(folder), *args], check=True, capture_output=True, timeout=30)
