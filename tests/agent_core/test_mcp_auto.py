"""Shared core: the ``mcp`` saver, from the background scan to the session start that acts on it."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time

import pytest
from mcp_helpers import (
    DAY,
    ROOT,
    agent,
    diagnose,
    git,
    known_for,
    read,
    saver_on,
    starts,
    trust,
    write,
)
from tokenops_core import cli, doctor, mcp_auto, mcp_failures, mcp_store, modes, settings, surface


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    h = tmp_path / "home"
    h.mkdir()
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(h))
    for name in ("LOCALAPPDATA", "XDG_CACHE_HOME"):
        monkeypatch.setenv(name, str(h / "cache"))
    for name in ("CLAUDE_CONFIG_DIR", "GEMINI_CLI_HOME", "COPILOT_HOME", "CODEX_HOME"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("TOKENOPS_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("TOKENOPS_DEBUG", "1")  # errors in the hook fail the test
    monkeypatch.setattr(mcp_auto, "_start_scan", lambda cwd: None)
    yield h
    surface.use(surface.CLAUDE_CODE)


@pytest.fixture
def project(tmp_path):
    p = tmp_path / "proj"
    p.mkdir()
    git(p, "init", "-q")
    trust(tmp_path / "home", p, tmp_path / "other")
    return p


def no_logs(since, project):
    return []


def session(find, project, logs=no_logs) -> str:
    """A scan, then the next session's start."""
    mcp_auto.scan(find, logs, str(project))
    return mcp_auto.at_start(str(project), logs)


def denied(home) -> list[str]:
    f = home / ".claude" / "settings.json"
    return [e["serverName"] for e in read(f).get("deniedMcpServers", [])] if f.exists() else []


# ---- the notice ---- #


def test_the_first_switch_off_in_a_project_says_everything_then_one_line_each(home, project):
    agent("claude")
    saver_on()
    known_for(8, "docs", "maps")
    note = session(diagnose("docs"), project)
    assert "  - docs: switched off in every project, not called in 7 days" in note
    assert "from your next session" in note
    assert "/tokenops:saver mcp restore docs (or all)" in note and "14 days" in note
    assert denied(home) == ["docs"]
    note = session(diagnose("docs", "maps"), project)
    assert note.count("\n") == 0
    assert "switched off MCP server maps from your next session: not called in 7 days" in note
    assert "saver mcp restore maps" in note
    assert session(diagnose("docs", "maps"), project) == ""


def test_the_first_notice_is_per_project(home, project, tmp_path):
    agent("claude")
    saver_on()
    known_for(8, "docs", "maps")
    session(diagnose("docs"), project)
    other = tmp_path / "other"
    other.mkdir()
    assert "Stop this:" in session(diagnose("maps"), other)


@pytest.mark.parametrize("config", [{"saver": False}, {"savers": {"mcp": "off"}}])
def test_nothing_happens_while_the_saver_is_off(home, project, config):
    agent("claude")
    saver_on(**config)
    known_for(8, "docs")
    assert session(diagnose("docs"), project) == "" and denied(home) == []


def test_it_is_off_until_you_turn_it_on():
    assert modes.DEFAULTS["mcp"] == "off"
    config: dict = {}
    assert "mcp can be on or off" in modes.set_mode(config, ["mcp", "ab"])


def test_an_agent_that_cannot_show_a_notice_says_it_at_the_next_command(home, project):
    agent("claude")
    saver_on()
    known_for(8, "docs")
    mcp_auto.scan(diagnose("docs"), no_logs, str(project))
    assert mcp_auto.at_start(str(project), no_logs, shown=False) == ""
    assert "docs: switched off" in mcp_auto.waiting_note()
    assert mcp_auto.waiting_note() == ""


# ---- unused for 7 days ---- #


@pytest.mark.parametrize("days, off", [(6.9, []), (7.1, ["docs"])])
def test_a_server_must_be_known_for_seven_days(home, project, days, off):
    agent("claude")
    saver_on()
    known_for(days, "docs")
    out = mcp_auto.command([], diagnose("docs"), no_logs, str(project))
    assert ("set up less than 7 days ago" in out) == (not off)
    assert "blocked by enterprise policy" in out  # Claude Code's own wording, explained
    session(diagnose("docs"), project)
    assert denied(home) == off


def test_a_first_start_in_the_logs_shows_a_server_is_old_enough(home, project):
    agent("claude")
    saver_on()
    starts("claude-ai-Gmail", 0, worked=1, days_old=9)
    session(diagnose("Gmail"), project)
    assert "claude.ai Gmail" not in denied(home) and denied(home) == ["Gmail"]


def test_the_period_is_a_setting(home, project):
    agent("claude")
    saver_on(mcp={"unused_days": 14})
    asked = []

    def find(days, top):
        asked.append(days)
        return diagnose("docs")(days, top)

    known_for(10, "docs")
    assert session(find, project) == "" and set(asked) == {14}


def test_a_call_after_the_scan_keeps_the_server_on(home, project, tmp_path):
    agent("claude")
    saver_on()
    known_for(8, "docs", "maps")
    mcp_auto.scan(diagnose("docs", "maps"), no_logs, str(project))
    log = tmp_path / "s.jsonl"
    log.write_text(
        '{"content":[{"type":"tool_use","name":"mcp__docs__search"}]}\n'
        '{"attachment":{"names":["mcp__maps__route"]}}\n'  # only listed
    )
    mcp_auto.at_start(str(project), lambda since, project: [str(log)])
    assert denied(home) == ["maps"]


# ---- 10 failed starts ---- #


def test_ten_failed_starts_in_a_row_switch_a_server_off_and_say_why(home, project):
    agent("claude")
    saver_on()
    why = 'Error POSTing: {"error":{"message":"MCP server requires authentication"}}'
    starts("claude-ai-Notion", 10, worked=1, why=why)
    starts("nine", 9, worked=1)
    note = session(diagnose(), project)
    assert "claude.ai Notion: switched off in every project, its last 10 starts failed: " in note
    assert "MCP server requires authentication" in note and "POSTing" not in note
    assert denied(home) == ["claude.ai Notion", "claude_ai_Notion"]


def test_a_start_that_works_again_or_an_old_failure_does_not_count(home):
    agent("claude")
    starts("old", 10, days_old=8)
    folder = home / "cache"
    assert mcp_failures.failing() == []
    starts("a", 10)
    assert [f.name for f in mcp_failures.failing()] == ["a"]
    logs = [p for p in folder.rglob("*.jsonl") if "mcp-logs-a" in str(p)]
    max(logs).write_text('{"debug":"Successfully connected (transport: sse) in 1ms"}')
    assert mcp_failures.failing() == []


def test_other_agents_do_not_read_claude_codes_logs(home):
    agent("claude")
    starts("a", 10)
    agent("codex")
    assert mcp_failures.failing() == []


def test_the_log_folders_name_is_matched_to_the_configured_name(home, project):
    agent("claude")
    saver_on()
    write(home / ".claude.json", {"mcpServers": {"my.server": {}}})
    starts("my-server", 10)
    session(diagnose(), project)
    assert "my.server" in denied(home)


# ---- turned back on: 14 days ---- #


def _later(monkeypatch, days: float) -> None:
    now = time.time()
    monkeypatch.setattr(time, "time", lambda: now + days * DAY)


@pytest.mark.parametrize("how", ["restore", "agent"])
def test_a_server_you_turn_back_on_is_left_alone_for_14_days(home, project, monkeypatch, how):
    agent("claude")
    saver_on()
    known_for(30, "docs")
    session(diagnose("docs"), project)
    if how == "restore":
        out = mcp_auto.command(["restore", "docs"], diagnose(), no_logs, str(project))
        assert "Turned back on: docs" in out and "14 days" in out
    else:
        write(home / ".claude" / "settings.json", {})
        assert "you turned docs back on" in mcp_auto.at_start(str(project), no_logs)
    assert session(diagnose("docs"), project) == "" and denied(home) == []
    entry = mcp_store.Store().at(mcp_store.GLOBAL)
    assert entry["back_on"][0]["server"] == "docs" and entry["back_on"][0]["how"] == how
    out = mcp_auto.command([], diagnose("docs"), no_logs, str(project))
    assert "Left alone because you turned it back on:\n  - docs: until " in out
    _later(monkeypatch, 13.9)
    assert session(diagnose("docs"), project) == ""
    _later(monkeypatch, 0.2)
    assert "docs" in session(diagnose("docs"), project) and denied(home) == ["docs"]


def test_the_doctor_leaves_it_out_too(home, project):
    agent("claude")
    saver_on()
    known_for(30, "docs")
    session(diagnose("docs"), project)
    assert mcp_auto.left_out("docs", "", (), str(project))  # off
    mcp_auto.restore(["all"], str(project))
    assert mcp_auto.left_out("docs", "", (), str(project))  # wanted
    assert not mcp_auto.left_out("maps", "", (), str(project))


def test_restore_names_what_it_can_and_rejects_the_rest(home, project):
    agent("claude")
    saver_on()
    known_for(30, "claude.ai Gmail", "maps")
    assert "has not switched off any" in mcp_auto.restore(["all"], str(project))
    session(diagnose("claude.ai Gmail", "maps"), project)
    assert 'Switched off: "claude.ai Gmail", maps' in mcp_auto.restore([], str(project))
    assert "did not switch off nope" in mcp_auto.restore(["nope"], str(project))
    mcp_auto.restore(["claude.ai", "Gmail"], str(project))  # not quoted
    assert denied(home) == ["maps"]
    mcp_auto.restore(["all"], str(project))
    assert not (home / ".claude" / "settings.json").exists()


# ---- per project, else everywhere ---- #


def _gemini(home, *servers: str, **spec) -> None:
    write(home / ".gemini" / "settings.json", {"mcpServers": {s: spec for s in servers}})


def _logs(tmp_path, by_project: dict):
    """Logs per project folder: {project: text}."""
    paths = {}
    for i, (p, text) in enumerate(by_project.items()):
        paths[str(p)] = tmp_path / f"log{i}.jsonl"
        paths[str(p)].write_text(text, encoding="utf-8")
    return lambda since, project: [str(f) for p, f in paths.items() if project in ("", p)]


GH = '{"toolCalls":[{"id":"1","name":"mcp_gh_list"}]}\n'


def test_a_project_switch_looks_at_that_projects_calls_only(home, project, tmp_path):
    agent("gemini")
    saver_on()
    _gemini(home, "gh")
    other = tmp_path / "other"
    other.mkdir()
    logs = _logs(tmp_path, {project: "{}\n", other: GH})
    note = session(diagnose(), project, logs)
    assert "gh: switched off in this project, not called in this project in 7 days" in note
    assert read(project / ".gemini" / "settings.json") == {"mcp": {"excluded": ["gh"]}}
    assert session(diagnose(), other, logs) == "" and not (other / ".gemini").exists()
    data = settings.read_json(mcp_store.FILE)
    assert [r["server"] for p in data["projects"].values() for r in p["off"]] == ["gh"]
    assert not data["global"]["off"]


def test_a_global_switch_counts_calls_in_every_project(home, project, tmp_path):
    agent("codex")
    saver_on()
    write(home / ".codex" / "config.toml", "[mcp_servers.gh]\n[mcp_servers.x]\n")
    call = '{"type":"function_call","name":"mcp__gh__list","call_id":"1"}\n'
    logs = _logs(tmp_path, {project: "{}\n", tmp_path / "other": call})
    session(diagnose(), project, logs)
    assert mcp_store.Store().off("")[0][1]["server"] == "x"  # kept as a global decision
    assert len(mcp_store.Store().off(str(project))) == 1  # and seen from the project


def test_the_store_reads_the_project_then_global(project, tmp_path):
    store = mcp_store.Store()
    rec = {"server": "a", "label": "a", "aliases": []}
    store.add(str(project), rec)
    store.add(mcp_store.GLOBAL, {**rec, "server": "b"})
    store.save()
    store = mcp_store.Store()
    assert [r["server"] for _, r in store.off(str(project))] == ["a", "b"]
    assert [r["server"] for _, r in store.off(str(tmp_path / "other"))] == ["b"]
    store.back_on(str(project), store.off(str(project))[0][1], "restore")
    assert store.snoozed(str(project), ["A"]) and not store.snoozed("", ["a"])


def test_a_project_is_its_git_root_and_home_is_none(home, project):
    (project / "src").mkdir()
    assert mcp_store.same_path(mcp_store.project(str(project / "src")), str(project))
    assert mcp_store.project(str(home)) == ""


def test_restoring_one_by_one_in_any_order_leaves_nothing_behind(home, project, tmp_path):
    agent("gemini")
    saver_on()
    _gemini(home, "a", "b")
    logs = _logs(tmp_path, {project: "{}\n"})
    session(diagnose(), project, logs)
    f = project / ".gemini" / "settings.json"
    assert read(f) == {"mcp": {"excluded": ["a", "b"]}}
    mcp_auto.restore(["a"], str(project))
    assert read(f) == {"mcp": {"excluded": ["b"]}}
    mcp_auto.restore(["b"], str(project))
    assert not f.parent.exists()


def test_no_sessions_is_no_evidence(home, project):
    agent("gemini")
    saver_on()
    _gemini(home, "gh")
    assert session(diagnose(), project) == ""


# ---- only the tools you use ---- #


def test_a_used_server_keeps_only_its_used_tools_where_all_are_sent(home, project, tmp_path):
    agent("gemini", deferred=False)
    saver_on()
    _gemini(home, "gh", command="x")
    logs = _logs(tmp_path, {project: GH + GH + '{"toolCalls":[{"id":"2","name":"mcp_gh_get"}]}\n'})
    note = session(diagnose(), project, logs)
    assert "gh: kept only the tools you use in every project, only 2 tools (get, list)" in note
    f = home / ".gemini" / "settings.json"
    assert read(f)["mcpServers"]["gh"] == {"command": "x", "includeTools": ["get", "list"]}
    mcp_auto.restore(["gh"], str(project))
    assert read(f)["mcpServers"]["gh"] == {"command": "x"}
    assert session(diagnose(), project, logs) == ""


def test_tools_are_left_alone_where_the_agent_loads_them_on_demand(home, project, tmp_path):
    agent("gemini", deferred=True)
    saver_on()
    _gemini(home, "gh")
    assert session(diagnose(), project, _logs(tmp_path, {project: GH})) == ""


def test_the_doctor_counts_calls_per_tool_and_flags_a_big_start(home, monkeypatch):
    agent("gemini", deferred=False, mcp_keep="includeTools")
    d = doctor.build(7, [], [])
    d.mcp_tools, d.overhead_tokens = {"gh": {"list": 3, "get": 1}}, 20_000
    text = "\n".join(t for _, t in doctor._unused_fixes(d, 1.0))
    assert "gh: list 3, get 1" in text and "includeTools" in text
    assert "saver set mcp on" in text and "compress" not in text
    d.overhead_tokens = 5_000
    assert doctor._unused_fixes(d, 1.0) == []


def test_the_doctor_recommends_the_saver_for_a_failing_server(home):
    agent("claude", mcp_off="run /mcp")
    d = doctor.build(7, [], [])
    d.failing = [("docs", "its last 10 starts failed: ECONNREFUSED")]
    [(_, text)] = doctor._unused_fixes(d, 1.0)
    assert "docs (its last 10 starts failed: ECONNREFUSED)" in text
    assert "/tokenops:saver set mcp on" in text and "mcp-off" not in text


# ---- the commands and the hook ---- #


def _cli(capsys, argv, find=None, logs=no_logs) -> str:
    cli.main(argv, find or diagnose(), mcp_logs=logs)
    return capsys.readouterr().out


def test_turning_it_on_shows_what_it_will_do_and_changes_nothing(
    home, project, capsys, monkeypatch
):
    agent("claude")
    monkeypatch.chdir(project)
    settings.save_config({"saver": True})
    known_for(8, "docs")
    out = _cli(capsys, ["saver", "set", "mcp", "on"], diagnose("docs"))
    assert "Would switch off (nothing changed yet):\n  - docs: not called in 7 days" in out
    assert denied(home) == []
    assert "docs: switched off" in mcp_auto.at_start(str(project), no_logs)
    out = _cli(capsys, ["saver", "set", "mcp", "off"])
    assert "1 MCP server stays off. Turn them back on with /tokenops:saver mcp restore all" in out
    assert "Turned back on: docs" in _cli(capsys, ["saver", "mcp", "restore", "docs"])
    assert "Use: /tokenops:saver mcp" in _cli(capsys, ["saver", "mcp", "nope"])


@pytest.mark.parametrize("old", ["mcp-off", "mcp-on"])
def test_the_old_commands_are_gone(home, capsys, old):
    agent("claude")
    assert _cli(capsys, ["saver", old]).startswith("Use: saver on | off")


def test_a_background_scan_then_the_real_hook_switch_a_server_off(home, project, tmp_path):
    """Gemini CLI's own scripts, as its hook runs them: the first start scans in the background,
    the next one switches off and says so."""
    data = tmp_path / "data"
    write(data / "config.json", {"saver": True, "savers": {"mcp": "on"}})
    user = write(home / ".gemini" / "settings.json", {"mcpServers": {"gh": {"command": "x"}}})
    before = user.read_bytes()
    chats = home / ".gemini" / "tmp" / "p" / "chats"
    chats.mkdir(parents=True)
    (chats / "session-1.jsonl").write_text('{"type":"user"}\n')
    (chats.parent / ".project_root").write_text(str(project))
    scripts = ROOT / "integrations" / "gemini-cli" / "scripts"
    payload = json.dumps({"session_id": "s", "cwd": str(project)}).encode()

    def start() -> dict:
        done = subprocess.run(
            [sys.executable, str(scripts / "tokenops_hook.py"), "SessionStart"],
            input=payload,
            capture_output=True,
            env={**os.environ},
            timeout=30,
        )
        return json.loads(done.stdout) if done.stdout.strip() else {}

    assert "systemMessage" not in start()
    for _ in range(100):
        scans = settings.read_json(mcp_auto.SCAN).get("projects", {})
        if any("at" in s for s in scans.values()):
            break
        time.sleep(0.2)
    assert "gh: switched off in this project" in start()["systemMessage"]
    assert read(project / ".gemini" / "settings.json") == {"mcp": {"excluded": ["gh"]}}
    assert user.read_bytes() == before and "systemMessage" not in start()
