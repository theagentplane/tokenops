"""Shared doctor core: turning unused MCP servers off and back on (``saver mcp-off``, ``mcp-on``).

Each agent's switch is tested against the file layout its own toggle writes (checked against
Gemini CLI 0.74.1, Qwen Code 0.30.9, Copilot CLI 1.0.129 and opencode 1.19.6 on 2026-12-21).
"""

from __future__ import annotations

import dataclasses
import json
import pathlib
import subprocess
import sys
from types import SimpleNamespace

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "integrations" / "core"))

from tokenops_core import doctor, mcp_switch, overhead, surface  # noqa: E402

RUNNING = mcp_switch.claude_running  # before the fixture replaces it


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    h = tmp_path / "home"
    h.mkdir()
    monkeypatch.setenv("HOME", str(h))
    monkeypatch.setenv("USERPROFILE", str(h))
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    monkeypatch.delenv("GEMINI_CLI_HOME", raising=False)
    monkeypatch.setenv("TOKENOPS_DATA", str(tmp_path / "data"))
    monkeypatch.setattr(mcp_switch, "claude_running", lambda listing=None: False)
    yield h
    surface.use(surface.CLAUDE_CODE)


def _agent(switch: str, name: str = "Agent", **kw) -> None:
    surface.use(
        dataclasses.replace(
            surface.CLAUDE_CODE, name=name, mcp_switch=switch, saver="/tokenops:saver on", **kw
        )
    )


def _diagnose(config: dict[str, str] | None = None, unused: list[str] | None = None):
    """A doctor that finds ``config`` (server: file) and ``unused`` (logged) servers unused."""
    found = [overhead.Unused("server", n, 3, 500, 0.5) for n in unused or []]
    d = SimpleNamespace(
        unused=found, unused_config=list(config or {}), unused_files=dict(config or {})
    )
    return lambda days, top: d


def _write(path: pathlib.Path, data: object) -> pathlib.Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return path


def _read(path: pathlib.Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def test_the_dry_run_changes_nothing_and_says_what_would_change(home):
    _agent("qwen", "Qwen Code")
    f = _write(home / ".qwen" / "settings.json", {"mcpServers": {"fs": {}, "web": {}}})
    before = f.read_text(encoding="utf-8")
    out = mcp_switch.command(["mcp-off"], _diagnose({"fs": str(f), "web": str(f)}))
    assert "dry run, nothing changed" in out and "per project" not in out
    assert 'add "fs" to mcp.excluded' in out and str(f) in out
    assert "/tokenops:saver mcp-off 30 apply fs web" in out
    assert f.read_text(encoding="utf-8") == before


def test_qwen_round_trip_keeps_your_own_exclusions(home):
    _agent("qwen", "Qwen Code")
    f = _write(
        home / ".qwen" / "settings.json",
        {"mcpServers": {"fs": {}, "web": {}}, "mcp": {"excluded": ["old"]}, "model": "q"},
    )
    d = _diagnose({"fs": str(f), "web": str(f)})
    out = mcp_switch.command(["mcp-off", "apply", "fs"], d)
    assert "Turned off 1 MCP server" in out
    assert _read(f)["mcp"]["excluded"] == ["old", "fs"]
    assert mcp_switch.already_off("fs", str(f))
    assert "fs" in mcp_switch.command(["mcp-on"], d)  # the list
    out = mcp_switch.command(["mcp-on", "all"], d)
    assert "Turned back on: fs" in out
    assert _read(f) == {
        "mcpServers": {"fs": {}, "web": {}},
        "mcp": {"excluded": ["old"]},
        "model": "q",
    }
    assert "has not turned off any" in mcp_switch.command(["mcp-on"], d)


def test_gemini_writes_the_enablement_file_its_own_disable_writes(home):
    _agent("gemini", "Gemini CLI")
    f = home / ".gemini" / "settings.json"
    _write(f, {"mcpServers": {"Docs": {}}})
    d = _diagnose({"Docs": str(f)})
    mcp_switch.command(["mcp-off", "apply", "all"], d)
    enablement = home / ".gemini" / "mcp-server-enablement.json"
    assert _read(enablement) == {"docs": {"enabled": False}}  # lowercased, as Gemini CLI does
    assert mcp_switch.already_off("Docs")
    mcp_switch.command(["mcp-on", "Docs"], d)
    assert _read(enablement) == {}


def test_copilot_adds_to_disabled_servers(home):
    _agent("copilot", "Copilot CLI")
    cfg = _write(home / ".copilot" / "mcp-config.json", {"mcpServers": {"fs": {}}})
    s = _write(home / ".copilot" / "settings.json", {"theme": "dark"})
    d = _diagnose({"fs": str(cfg)})
    mcp_switch.command(["mcp-off", "apply", "fs"], d)
    assert _read(s) == {"theme": "dark", "disabledMcpServers": ["fs"]}
    mcp_switch.command(["mcp-on", "all"], d)
    assert _read(s) == {"theme": "dark"}  # the list TokenOps added is gone again


def test_codex_sets_enabled_false_and_restores_the_line_it_replaced(home):
    _agent("codex", "Codex")
    f = home / ".codex" / "config.toml"
    f.parent.mkdir(parents=True)
    text = (
        'model = "gpt-5"\n\n[mcp_servers.fs]\ncommand = "npx"\n\n'
        '[mcp_servers."web-x"]\nenabled = true\nurl = "https://x"\n'
    )
    f.write_text(text, encoding="utf-8")
    d = _diagnose({"fs": str(f), "web-x": str(f)})
    mcp_switch.command(["mcp-off", "apply", "all"], d)
    after = f.read_text(encoding="utf-8")
    assert '[mcp_servers.fs]\nenabled = false\ncommand = "npx"' in after
    assert '[mcp_servers."web-x"]\nenabled = false\nurl' in after
    assert overhead.configured((f"{f}#toml",)) == {}  # the doctor sees both off
    mcp_switch.command(["mcp-on", "all"], d)
    assert f.read_text(encoding="utf-8") == text


def test_antigravity_and_opencode_set_their_flag(home):
    _agent("antigravity", "Antigravity")
    a = _write(
        home / ".gemini" / "config" / "mcp_config.json", {"mcpServers": {"fs": {"command": "x"}}}
    )
    mcp_switch.command(["mcp-off", "apply", "fs"], _diagnose({"fs": str(a)}))
    assert _read(a)["mcpServers"]["fs"] == {"command": "x", "disabled": True}
    mcp_switch.command(["mcp-on", "fs"], _diagnose())
    assert _read(a)["mcpServers"]["fs"] == {"command": "x"}

    _agent("opencode", "opencode")
    o = _write(home / "opencode.json", {"mcp": {"fs": {"type": "local", "enabled": True}}})
    mcp_switch.command(["mcp-off", "apply", "fs"], _diagnose({"fs": str(o)}))
    assert _read(o)["mcp"]["fs"]["enabled"] is False
    mcp_switch.command(["mcp-on", "all"], _diagnose())
    assert _read(o)["mcp"]["fs"]["enabled"] is True


def test_a_file_with_comments_is_never_rewritten(home):
    _agent("qwen", "Qwen Code")
    f = home / ".qwen" / "settings.json"
    f.parent.mkdir(parents=True)
    f.write_text('{\n  // mine\n  "mcpServers": {"fs": {}}\n}\n', encoding="utf-8")
    before = f.read_text(encoding="utf-8")
    out = mcp_switch.command(["mcp-off", "apply", "fs"], _diagnose({"fs": str(f)}))
    assert "has comments" in out and "Nothing turned off" in out
    assert f.read_text(encoding="utf-8") == before


def test_only_servers_in_the_list_can_be_turned_off(home):
    _agent("qwen", "Qwen Code")
    f = _write(home / ".qwen" / "settings.json", {"mcpServers": {"fs": {}}})
    out = mcp_switch.command(["mcp-off", "apply", "github"], _diagnose({"fs": str(f)}))
    assert "Not in the list" in out and "github" in out
    assert "mcp" not in _read(f)


def test_a_backup_and_a_record_are_kept(home, tmp_path):
    _agent("qwen", "Qwen Code")
    f = _write(home / ".qwen" / "settings.json", {"mcpServers": {"fs": {}}})
    mcp_switch.command(["mcp-off", "apply", "fs"], _diagnose({"fs": str(f)}))
    backups = list((tmp_path / "data" / "mcp-backups").iterdir())
    assert len(backups) == 1 and _read(backups[0]) == {"mcpServers": {"fs": {}}}
    record = _read(tmp_path / "data" / "mcp-off.json")["off"]
    assert record[0]["server"] == "fs" and record[0]["file"] == str(f)


def test_claude_code_turns_servers_off_in_every_project(home):
    _agent("claude", "Claude Code", mcp_off="run /mcp, pick it and choose Disable (per project)")
    f = _write(
        home / ".claude.json",
        {
            "numStartups": 4,
            "projects": {
                "/a": {"disabledMcpServers": ["x"]},
                "/b": {"enabledMcpServers": ["computer-use"]},
            },
        },
    )
    d = _diagnose(unused=["claude_ai_Google_Drive", "computer-use", "plugin_foo_bar"])
    dry = mcp_switch.command(["mcp-off"], d)
    assert '"claude.ai Google Drive" off in every project' in dry
    assert "plugin_foo_bar: by hand" in dry
    out = mcp_switch.command(["mcp-off", "apply", "all"], d)
    assert mcp_switch.PER_PROJECT in dry and mcp_switch.PER_PROJECT in out
    data = _read(f)
    assert data["projects"]["/a"]["disabledMcpServers"] == [
        "x",
        "claude_ai_Google_Drive",
        "claude.ai Google Drive",
        "computer-use",
    ]
    assert data["projects"]["/b"]["enabledMcpServers"] == []
    assert data["projects"]["/b"]["disabledMcpServers"] == [
        "claude_ai_Google_Drive",
        "claude.ai Google Drive",
    ]
    mcp_switch.command(["mcp-on", "all"], d)
    data = _read(f)
    assert data["projects"]["/a"]["disabledMcpServers"] == ["x"]
    assert data["projects"]["/b"]["enabledMcpServers"] == ["computer-use"]
    assert data["numStartups"] == 4


def test_claude_code_mcp_on_leaves_no_empty_list_behind(home):
    _agent("claude", "Claude Code")
    before = {"projects": {"/a": {"allowedTools": []}, "/b": {"disabledMcpServers": []}}}
    f = _write(home / ".claude.json", before)
    d = _diagnose(unused=["one", "two"])
    mcp_switch.command(["mcp-off", "apply", "all"], d)
    assert _read(f)["projects"]["/a"]["disabledMcpServers"] == ["one", "two"]
    mcp_switch.command(["mcp-on", "all"], d)
    assert _read(f) == before


def test_claude_code_is_never_changed_while_it_runs(home, monkeypatch):
    _agent("claude", "Claude Code")
    f = _write(home / ".claude.json", {"projects": {"/a": {}}})
    monkeypatch.setattr(mcp_switch, "claude_running", lambda listing=None: True)
    out = mcp_switch.command(
        ["mcp-off", "apply", "computer-use"], _diagnose(unused=["computer-use"])
    )
    assert "Quit every Claude Code session" in out and "saver mcp-off 30 apply computer-use" in out
    assert _read(f) == {"projects": {"/a": {}}}


@pytest.mark.parametrize(
    ("line", "running"),
    [
        ("claude|claude --resume", True),
        ("claude.exe|C:\\Users\\x\\.local\\bin\\claude.exe", True),
        ("node.exe|node C:\\npm\\node_modules\\@anthropic-ai\\claude-code\\cli.js", True),
        ("Claude.exe|C:\\Program Files\\Claude\\Claude.exe", False),  # the desktop app
        ("bash|bash -c claude-notes", False),
    ],
)
def test_claude_code_processes_are_recognised(line, running):
    assert RUNNING(lambda: [line]) is running


@pytest.mark.parametrize("code,out", [(1, ""), (1, "bash|bash\n"), (0, ""), (0, " \n"), (0, None)])
def test_a_failed_process_listing_counts_as_running(monkeypatch, code, out):
    done = subprocess.CompletedProcess([], code, stdout=out)
    monkeypatch.setattr(mcp_switch.subprocess, "run", lambda *a, **kw: done)
    assert RUNNING() is True


def test_a_process_listing_that_cannot_start_counts_as_running(monkeypatch):
    def fail(*a, **kw):
        raise subprocess.TimeoutExpired("ps", 30)

    monkeypatch.setattr(mcp_switch.subprocess, "run", fail)
    assert RUNNING() is True


def test_a_good_process_listing_without_claude_code_is_not_running(monkeypatch):
    done = subprocess.CompletedProcess([], 0, stdout="bash|bash -l\n")
    monkeypatch.setattr(mcp_switch.subprocess, "run", lambda *a, **kw: done)
    assert RUNNING() is False


def test_agents_without_a_switch_say_how_by_hand(home):
    _agent("", "Cursor", mcp_off="switch it off in Cursor Settings, Tools & MCP")
    out = mcp_switch.command(["mcp-off"], _diagnose({"fs": "/x/mcp.json"}))
    assert "fs: by hand, switch it off in Cursor Settings" in out
    assert "apply" not in out
    _agent("", "Pi", mcp_off="")
    assert "has no MCP servers" in mcp_switch.command(["mcp-off"], _diagnose())


def test_the_doctor_skips_servers_the_agent_already_turned_off(home, tmp_path):
    _agent(
        "gemini",
        "Gemini CLI",
        mcp_files=("~/.gemini/settings.json#mcpServers",),
        mcp_off="run /mcp disable {name} in Gemini CLI",
    )
    _write(home / ".gemini" / "settings.json", {"mcpServers": {"fs": {}, "web": {}}})
    _write(home / ".gemini" / "mcp-server-enablement.json", {"web": {"enabled": False}})
    log = tmp_path / "chat.jsonl"
    log.write_text('{"type": "user"}\n', encoding="utf-8")
    d = doctor.build(30, [], [], logs=[str(log)])
    assert d.unused_config == ["fs"]
    assert d.unused_files["fs"].endswith("settings.json")
    fixes = " ".join(t for _, t in doctor._unused_fixes(d, 100.0))
    assert "Or let TokenOps do it, with a dry run first: /tokenops:saver mcp-off." in fixes


UID = "e052b89a-26f4-47fd-bc1e-dc33c07c0726"
NAMELESS = "28f752de-d852-4ab8-918d-06300881234a"


def _connectors():
    d = SimpleNamespace(
        unused=[
            overhead.Unused(
                "server", "Gmail", 3, 500, 0.5, ("claude.ai Gmail", "claude_ai_Gmail", UID)
            ),
            overhead.Unused("server", NAMELESS, 3, 500, 0.5),
        ],
        unused_config=[],
        unused_files={},
    )
    return lambda days, top: d


def test_claude_code_writes_every_name_of_a_connector_and_undoes_them_all(home):
    _agent("claude", "Claude Code")
    before = {
        "projects": {
            "/a": {"disabledMcpServers": ["claude.ai Gmail"]},  # the user's own
            "/b": {"enabledMcpServers": ["claude.ai Gmail", "mine"]},
            "/c": {},
        }
    }
    f = _write(home / ".claude.json", before)
    d = _connectors()
    mcp_switch.command(["mcp-off", "apply", "gmail"], d)
    projects = _read(f)["projects"]
    assert set(projects["/c"]["disabledMcpServers"]) == {
        "Gmail",
        "claude.ai Gmail",
        "claude_ai_Gmail",
        UID,
    }
    assert projects["/a"]["disabledMcpServers"].count("claude.ai Gmail") == 1
    assert projects["/b"]["enabledMcpServers"] == ["mine"]
    mcp_switch.command(["mcp-on", "Gmail"], d)
    after = _read(f)["projects"]
    assert after["/a"] == before["projects"]["/a"] and after["/c"] == {}
    assert after["/b"] == {"enabledMcpServers": ["mine", "claude.ai Gmail"]}


def test_a_connector_id_is_never_shown_alone(home):
    _agent("claude", "Claude Code")
    f = _write(home / ".claude.json", {"projects": {"/a": {}}})
    d = _connectors()
    out = mcp_switch.command(["mcp-off"], d)
    assert "  - Gmail (connector e052b89a): " in out and f'"{UID}"' in out  # what it writes
    assert "  - connector 28f752de, name not in your logs: " in out
    assert f"- {NAMELESS}" not in out and "apply Gmail 28f752de (or all)" in out
    out = mcp_switch.command(["mcp-off", "apply", "28f752de"], d)
    assert "connector 28f752de, name not in your logs: off" in out
    assert _read(f)["projects"]["/a"]["disabledMcpServers"] == [NAMELESS]
    assert "connector 28f752de, name not in your logs" in mcp_switch.command(["mcp-on"], d)
    mcp_switch.command(["mcp-on", "28f752de"], d)
    assert _read(f) == {"projects": {"/a": {}}}


def test_claude_code_leaves_out_servers_already_off_everywhere(home):
    _agent("claude", "Claude Code")
    f = _write(
        home / ".claude.json",
        {"projects": {"/a": {"enabledMcpServers": ["computer-use"]}, "/b": {}}},
    )
    d = _diagnose(unused=["computer-use", "docs"])
    mcp_switch.command(["mcp-off", "apply", "computer-use"], d)
    out = mcp_switch.command(["mcp-off"], d)
    assert "computer-use" not in out and "  - docs: " in out
    mcp_switch.command(["mcp-off", "apply", "all"], d)
    assert "Nothing to turn off" in mcp_switch.command(["mcp-off"], d)
    data = _read(f)
    data["projects"]["/new"] = {}  # a project opened since: both are on there
    _write(f, data)
    out = mcp_switch.command(["mcp-off"], d)
    assert "  - computer-use: " in out and "  - docs: " in out


def test_a_connector_off_under_one_name_only_is_still_listed(home):
    _agent("claude", "Claude Code")
    names = ["Gmail", "claude.ai Gmail", "claude_ai_Gmail", UID]
    f = _write(home / ".claude.json", {"projects": {"/a": {"disabledMcpServers": names[:2]}}})
    assert "  - Gmail (connector" in mcp_switch.command(["mcp-off"], _connectors())
    _write(f, {"projects": {"/a": {"disabledMcpServers": names}}})
    assert "Gmail" not in mcp_switch.command(["mcp-off"], _connectors())


def test_a_server_that_is_merely_not_enabled_is_still_listed(home):
    _agent("claude", "Claude Code")
    _write(home / ".claude.json", {"projects": {"/a": {"enabledMcpServers": []}}})
    d = _diagnose(unused=["computer-use"])
    assert "  - computer-use: " in mcp_switch.command(["mcp-off"], d)
