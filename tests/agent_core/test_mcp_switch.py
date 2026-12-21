"""Shared core: switching one MCP server off and back on with each agent's documented control
(checked against Claude Code 2.1.351, Codex 0.178.0, Gemini CLI 0.74.0, Copilot CLI 1.0.129,
opencode 1.19.6 and Antigravity 1.6.1 on 2026-12-21; Qwen Code from its docs)."""

from __future__ import annotations

import subprocess
from types import SimpleNamespace

import pytest
from mcp_helpers import agent, deny, git, read, trust, write
from tokenops_core import mcp_switch, surface

UID = "e052b89a-26f4-47fd-bc1e-dc33c07c0726"


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    h = tmp_path / "home"
    h.mkdir()
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(h))
    for name in ("CLAUDE_CONFIG_DIR", "GEMINI_CLI_HOME", "COPILOT_HOME", "CODEX_HOME"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("TOKENOPS_DATA", str(tmp_path / "data"))
    yield h
    surface.use(surface.CLAUDE_CODE)


@pytest.fixture
def project(tmp_path):
    p = tmp_path / "proj"
    p.mkdir()
    git(p, "init", "-q")
    return p


def _round_trip(t: mcp_switch.Target, file, before: bytes | None) -> dict:
    """Off, check the record holds, back on, and the file is as it was."""
    rec = mcp_switch.off(t)
    assert isinstance(rec, dict), rec
    changed = read(file) if file.suffix == ".json" else {}
    assert mcp_switch.state(rec) == "off"
    assert mcp_switch.off(t) != rec  # a second time changes nothing
    assert mcp_switch.undo(rec) == ""
    assert (file.read_bytes() if file.exists() else None) == before
    assert mcp_switch.undo(rec) == mcp_switch.ON_ALREADY
    return changed


# ---- Claude Code ---- #


def test_claude_denies_every_name_of_a_connector_and_leaves_yours(home):
    agent("claude")
    f = write(home / ".claude" / "settings.json", {"a": 1, "deniedMcpServers": deny("mine")})
    before = f.read_bytes()
    t = mcp_switch.plan("Gmail", "", ("claude.ai Gmail", "claude_ai_Gmail", UID))
    assert (t.scope, t.label) == (mcp_switch.EVERYWHERE, "Gmail (connector e052b89a)")
    changed = _round_trip(t, f, before)
    names = [e["serverName"] for e in changed["deniedMcpServers"]]
    assert names == ["mine", "Gmail", "claude.ai Gmail", "claude_ai_Gmail", UID]


def test_claude_restore_leaves_no_empty_list_or_file(home):
    agent("claude")
    f = home / ".claude" / "settings.json"
    _round_trip(mcp_switch.plan("a", ""), f, None)
    write(f, {"model": "x"})
    _round_trip(mcp_switch.plan("a", ""), f, f.read_bytes())


def test_claude_settings_follow_its_config_folder(home, tmp_path, monkeypatch):
    agent("claude")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "cc"))
    mcp_switch.off(mcp_switch.plan("a", ""))
    assert read(tmp_path / "cc" / "settings.json") == {"deniedMcpServers": deny("a")}


def test_removing_one_name_of_a_connector_counts_as_turned_back_on(home):
    agent("claude")
    rec = mcp_switch.off(mcp_switch.plan("Gmail", "", ("claude.ai Gmail",)))
    f = home / ".claude" / "settings.json"
    write(f, {"deniedMcpServers": deny("Gmail")})
    assert mcp_switch.state(rec) == "on"
    assert mcp_switch.undo(rec) == "" and not f.exists()


def test_a_connector_denied_by_its_real_name_is_off(home):
    agent("claude")
    write(home / ".claude" / "settings.json", {"deniedMcpServers": deny("claude.ai Notion")})
    assert mcp_switch.already_off("claude_ai_Notion")
    assert not mcp_switch.already_off("claude_ai_Notion", "", (UID,))  # still on in the app


def test_a_connector_id_never_stands_alone(home):
    agent("claude")
    t = mcp_switch.plan(UID, "")
    assert (t.pick, t.label) == ("e052b89a", "connector e052b89a, name not in your logs")


def test_claude_plugin_servers_are_by_hand(home):
    agent("claude")
    t = mcp_switch.plan("plugin:x:docs", "")
    assert t.manual and isinstance(mcp_switch.off(t), str)
    assert not (home / ".claude").exists()


@pytest.mark.parametrize("text", ['{"a": 1, // mine\n}', "[]"])
def test_a_file_tokenops_would_damage_is_left_alone(home, text):
    agent("claude")
    f = write(home / ".claude" / "settings.json", text)
    t = mcp_switch.plan("a", "")
    assert "lose the comments" in t.manual and isinstance(mcp_switch.off(t), str)
    assert f.read_text(encoding="utf-8") == text


# ---- project first ---- #


@pytest.mark.parametrize("how", ["gemini", "qwen"])
def test_gemini_and_qwen_exclude_in_the_project(home, project, how):
    agent(how)
    trust(home, project)
    user = write(home / f".{how}" / "settings.json", {"mcpServers": {"a": {}}})
    before = user.read_bytes()
    t = mcp_switch.plan("a", str(user), (), str(project))
    assert t.scope == mcp_switch.PROJECT
    f = project / f".{how}" / "settings.json"
    assert _round_trip(t, f, None) == {"mcp": {"excluded": ["a"]}}
    assert not f.parent.exists() and user.read_bytes() == before
    mcp_switch.off(t)
    assert mcp_switch.already_off("a", str(user), (), str(project))
    assert not mcp_switch.already_off("a", str(user), (), str(home))


def test_qwen_carries_your_own_exclusions_over(home, project):
    agent("qwen")
    user = write(home / ".qwen" / "settings.json", {"mcp": {"excluded": ["b"]}})
    rec = mcp_switch.off(mcp_switch.plan("a", str(user), (), str(project)))
    f = project / ".qwen" / "settings.json"
    assert read(f) == {"mcp": {"excluded": ["a", "b"]}}
    write(f, {"mcp": {"excluded": ["a"]}})  # b back on is not a back on
    assert mcp_switch.state(rec) == "off"


@pytest.mark.parametrize("how", ["gemini", "opencode"])
def test_a_project_file_in_git_is_never_changed(home, project, how):
    agent(how)
    trust(home, project)
    shared, key = {
        "gemini": (project / ".gemini" / "settings.json", "mcpServers"),
        "opencode": (project / "opencode.json", "mcp"),
    }[how]
    write(shared, {"theme": "x"})
    git(project, "add", "-A")
    user = {"gemini": home / ".gemini/settings.json", "opencode": home / "opencode.json"}[how]
    write(user, {key: {"a": {"command": "x"}}})
    t = mcp_switch.plan("a", str(user), (), str(project))
    assert (t.scope, t.file) == (mcp_switch.EVERYWHERE, str(user))
    _round_trip(t, user, user.read_bytes())
    assert read(shared) == {"theme": "x"}


def test_an_untrusted_gemini_folder_falls_back_to_the_user_settings(home, project):
    agent("gemini")
    user = write(home / ".gemini" / "settings.json", {"theme": "x"})  # trust is on by default

    def scope() -> str:
        return mcp_switch.plan("a", str(user), (), str(project)).scope

    assert scope() == mcp_switch.EVERYWHERE
    trust(home, project.parent)
    assert scope() == mcp_switch.PROJECT
    write(home / ".gemini" / "trustedFolders.json", {str(project): "DO_NOT_TRUST"})
    assert scope() == mcp_switch.EVERYWHERE
    write(user, {"security": {"folderTrust": {"enabled": False}}})
    assert scope() == mcp_switch.PROJECT


def test_opencode_overrides_in_the_project(home, project):
    agent("opencode")
    user = write(home / "opencode.json", {"mcp": {"a": {"command": ["x"]}}})
    t = mcp_switch.plan("a", str(user), (), str(project))
    f = project / "opencode.json"
    assert _round_trip(t, f, None) == {"mcp": {"a": {"enabled": False}}}
    write(user, {"mcp": {"servers": {"a": {"command": ["x"]}}}})  # version 2's layout
    t = mcp_switch.plan("a", str(user), (), str(project))
    assert t.scope == mcp_switch.EVERYWHERE
    changed = _round_trip(t, user, user.read_bytes())
    assert changed["mcp"]["servers"]["a"]["disabled"] is True


CODEX = '[mcp_servers.a]\r\ncommand = "x"\r\n\r\n[mcp_servers."b c"]\r\nenabled = true # mine\r\n'


@pytest.mark.parametrize("name", ["a", "b c"])
def test_codex_changes_the_file_that_sets_the_server_up(home, project, name):
    agent("codex")
    f = write(home / ".codex" / "config.toml", CODEX)
    t = mcp_switch.plan(name, str(f), (), str(project))
    # an override in the project would stop Codex from starting once the server is removed
    assert t.scope == mcp_switch.EVERYWHERE and not (project / ".codex").exists()
    rec = mcp_switch.off(t)
    assert f.read_bytes().count(b"enabled = false\r\n") == 1
    assert mcp_switch.state(rec) == "off" and mcp_switch.undo(rec) == ""
    assert f.read_bytes() == CODEX.encode()
    write(f, "")
    assert mcp_switch.state(rec) == "gone"


# ---- the agent's own command ---- #


@pytest.fixture
def commands(home, monkeypatch):
    """``copilot`` and ``agy``, as far as ``mcp disable|enable`` goes."""
    ran = []
    real = subprocess.run

    def run(args, **kw):
        if args[0] not in ("copilot", "agy"):
            return real(args, **kw)
        ran.append(args)
        program, _, verb, name = args
        if program == "copilot":
            write(
                home / ".copilot" / "settings.json",
                {"disabledMcpServers": [name]} if verb == "disable" else {},
            )
        else:
            f = home / ".gemini" / "config" / "mcp_config.json"
            data = read(f)
            data["mcpServers"][name].update(disabled=verb == "disable")
            write(f, data)
        return SimpleNamespace(returncode=0, stdout=b"")

    monkeypatch.setattr(mcp_switch.shutil, "which", lambda name: name)
    monkeypatch.setattr(mcp_switch.subprocess, "run", run)
    return ran


@pytest.mark.parametrize("how, program", [("copilot", "copilot"), ("antigravity", "agy")])
def test_copilot_and_antigravity_are_switched_by_their_own_command(home, commands, how, program):
    agent(how)
    f = home / {"copilot": ".copilot/mcp-config.json"}.get(how, ".gemini/config/mcp_config.json")
    write(f, {"mcpServers": {"a": {"command": "x"}}})
    rec = mcp_switch.off(mcp_switch.plan("a", str(f)))
    assert commands == [[program, "mcp", "disable", "a"]] and mcp_switch.state(rec) == "off"
    assert mcp_switch.undo(rec) == "" and mcp_switch.state(rec) == "on"
    assert commands[-1] == [program, "mcp", "enable", "a"]


@pytest.mark.parametrize("name", ["a & calc", "--all", "a|b", "%PATH%"])
def test_a_name_a_shell_could_misread_is_by_hand(home, commands, name):
    agent("copilot", mcp_off="run copilot mcp disable {name}")
    assert mcp_switch.plan(name, "x.json").manual
    assert commands == []


def test_a_missing_command_changes_nothing(home, monkeypatch):
    agent("copilot")
    monkeypatch.setattr(mcp_switch.shutil, "which", lambda name: None)
    assert "not on the PATH" in mcp_switch.off(mcp_switch.plan("a", ""))
    assert not (home / ".copilot").exists()


# ---- only the tools you use ---- #


def test_gemini_keeps_only_the_used_tools_where_the_server_is_set_up(home, project):
    agent("gemini", deferred=False)
    f = write(home / ".gemini" / "settings.json", {"mcpServers": {"gh": {"command": "x"}}})
    t = mcp_switch.plan_tools("gh", str(f), ["list"], str(project))
    assert t.scope == mcp_switch.EVERYWHERE
    changed = _round_trip(t, f, f.read_bytes())
    assert changed["mcpServers"]["gh"] == {"command": "x", "includeTools": ["list"]}


def test_codex_keeps_only_the_used_tools(home):
    agent("codex")
    f = write(home / ".codex" / "config.toml", CODEX)
    rec = mcp_switch.off(mcp_switch.plan_tools("a", str(f), ["x", "y"]))
    assert 'enabled_tools = ["x", "y"]' in f.read_text(encoding="utf-8")
    assert mcp_switch.undo(rec) == "" and f.read_bytes() == CODEX.encode()


@pytest.mark.parametrize("own", ["includeTools", "excludeTools"])
def test_a_tool_list_of_yours_is_kept(home, own):
    agent("gemini", deferred=False)
    f = write(home / ".gemini" / "settings.json", {"mcpServers": {"gh": {own: ["b"]}}})
    assert mcp_switch.plan_tools("gh", str(f), ["a"]) is None


# ---- never the agent's own state ---- #


@pytest.mark.parametrize(
    "how", ["claude", "gemini", "qwen", "codex", "copilot", "antigravity", "opencode"]
)
def test_no_file_an_agent_keeps_for_itself_is_written(home, project, commands, how, monkeypatch):
    """Off and on again, watching every file TokenOps itself writes."""
    agent(how)
    own = write(home / ".claude.json", {"projects": {str(project): {}}})
    before = own.read_bytes()
    file = {
        "codex": write(home / ".codex" / "config.toml", CODEX),
        "antigravity": write(
            home / ".gemini" / "config" / "mcp_config.json", {"mcpServers": {"a": {}}}
        ),
        "opencode": write(home / "opencode.json", {"mcp": {"a": {}}}),
    }.get(how, home / "none.json")
    wrote = []
    real = mcp_switch._write_text
    monkeypatch.setattr(
        mcp_switch, "_write_text", lambda p, text: (wrote.append(str(p)), real(p, text))[1]
    )
    rec = mcp_switch.off(mcp_switch.plan("a", str(file), (), str(project)))
    assert isinstance(rec, dict) and mcp_switch.undo(rec) == ""
    allowed = {"settings.json", "config.toml", "opencode.json"}
    assert {p.replace("\\", "/").rsplit("/", 1)[1] for p in wrote} <= allowed
    assert bool(wrote) == (how not in mcp_switch.CLI)
    assert own.read_bytes() == before
    assert not (home / ".gemini" / "mcp-server-enablement.json").exists()


def test_the_code_names_no_internal_file_to_write():
    """The two files are read or named in docs only."""
    source = open(mcp_switch.__file__, encoding="utf-8").read()
    assert source.count("mcp-server-enablement") == 1  # the module's own docstring
    assert "disabledMcpServers" in source and "_claude_off" not in source


def test_each_file_is_copied_before_its_first_change(home, tmp_path):
    agent("claude")
    f = write(home / ".claude" / "settings.json", {"model": "x"})
    before = f.read_bytes()
    rec = mcp_switch.off(mcp_switch.plan("a", ""))
    assert open(rec["backup"], "rb").read() == before
    assert str(tmp_path / "data") in rec["backup"]
