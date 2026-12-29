"""``docs/savers.md`` lists each saver under exactly the agents that can run it, with their command."""

from __future__ import annotations

import pathlib
import re
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
GUIDE = (ROOT / "docs" / "savers.md").read_text(encoding="utf-8")
PLUGINS = {
    "claude-code": "tokenops_cc",
    "codex": "tokenops_codex",
    "gemini-cli": "tokenops_gemini",
    "antigravity": "tokenops_agy",
    "copilot-cli": "tokenops_copilot",
    "cursor": "tokenops_cursor",
    "qwen-code": "tokenops_qwen",
    "opencode": "tokenops_opencode",
    "pi": "tokenops_pi",
}
SHOWN = {"Copilot CLI": "GitHub Copilot"}
ASK = (
    "import sys; sys.path.insert(0, sys.argv[1]); __import__(sys.argv[2]);"
    "from tokenops_core import modes, surface; s = surface.current();"
    "print(s.name); print(s.saver.rsplit(' ', 1)[0]);"
    "print(*(n for n in modes.SAVERS if not modes.why_not(n)))"
)


def _guide() -> dict[str, dict[str, str]]:
    """Saver -> agent -> the text of its collapsible."""
    out = {}
    for section in re.split(r"^## ", GUIDE, flags=re.M):
        if name := re.search(r"^Setting name: `(\w+)`", section, flags=re.M):
            out[name[1]] = dict(
                re.findall(r"<summary><b>(.+?)</b></summary>(.+?)</details>", section, flags=re.S)
            )
    return out


@pytest.mark.parametrize("plugin", PLUGINS)
def test_the_guide_matches_what_the_agent_can_run(plugin):
    scripts = ROOT / "integrations" / plugin / "scripts"
    asked = subprocess.run(
        [sys.executable, "-c", ASK, str(scripts), PLUGINS[plugin]],
        capture_output=True,
        text=True,
        check=True,
    )
    name, command, savers = asked.stdout.splitlines()
    agent = SHOWN.get(name, name)
    guide = _guide()
    assert {s for s, agents in guide.items() if agent in agents} == set(savers.split())
    for saver in savers.split():
        typed = re.findall(r"^\| `(.+?)` \|", guide[saver][agent], flags=re.M)
        assert typed and all(line.startswith(command + " ") for line in typed)
