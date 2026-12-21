"""Shared doctor core: what every call starts with, and MCP servers and skills never used."""

from __future__ import annotations

import json
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "integrations" / "core"))

from tokenops_core import calls, doctor, overhead, surface  # noqa: E402

MODEL = "claude-opus-5-5"


@pytest.fixture(autouse=True)
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("TOKENOPS_DATA", str(tmp_path))
    yield
    surface.use(surface.CLAUDE_CODE)


def _prompts(session: str, n: int = 20, ctx: int = 70_000) -> list[calls.Prompt]:
    p = calls.Prompt(1_000.0, "work", "proj", session)
    for i in range(n):
        usage = {"input_tokens": 5, "output_tokens": 100, "cache_read_input_tokens": ctx}
        p.calls.append(calls.new_call(1_000.0 + 10 * i, MODEL, usage, 10 if i else None))
    return [p]


def _start(session: str, gmail: int = 2_000, docs: int = 4_000) -> overhead.Start:
    return overhead.Start(
        session,
        parts={"system": 32_000, "skills": 20_000, "mcp_names": 6_000},
        servers={"claude_ai_gmail": gmail, "claude_ai_docs": docs},
        skills={"pptx": 400, "adr": 800, "tokenops:doctor": 200},
        names={"claude_ai_gmail": "claude.ai Gmail", "claude_ai_docs": "claude.ai Docs"},
    )


def test_parts_are_median_tokens_largest_first():
    starts = [_start("a"), _start("b")]
    assert overhead.parts(starts) == [
        ("system prompt", 8_000),
        ("skill list", 5_000),
        ("MCP tool names", 1_500),
    ]
    assert overhead.parts([]) == []


def test_unused_servers_and_skills_are_priced_from_the_calls_that_carried_them():
    sessions = [f"/logs/{x}.jsonl" for x in "abc"]
    starts = [_start(s) for s in sessions]
    prompts = [p for s in sessions for p in _prompts(s)]
    found = overhead.unused(starts, prompts, {"claude_ai_docs"}, {"plugin:pptx", "tokenops:doctor"})
    assert [(u.kind, u.name, u.sessions, u.tokens) for u in found] == [
        ("server", "claude.ai Gmail", 3, 500),
        ("skill", "adr", 3, 200),
    ]
    # 500 tokens of every call's ~70k input, each read from the cache at $0.20 per million
    per_call = 500 * 0.20 / 1e6
    assert found[0].usd == pytest.approx(3 * 20 * per_call, rel=0.01)


def test_servers_or_skills_in_too_few_sessions_are_not_flagged():
    starts = [_start("/logs/a.jsonl"), _start("/logs/b.jsonl")]
    assert overhead.unused(starts, [], set(), set()) == []


def test_configured_reads_json_toml_and_jsonc_and_skips_servers_turned_off(tmp_path):
    (tmp_path / "settings.json").write_text(
        json.dumps({"mcpServers": {"github": {}, "old": {"disabled": True}}}), encoding="utf-8"
    )
    (tmp_path / "config.toml").write_text(
        '[mcp_servers.docs]\ncommand = "x"\n\n[mcp_servers."off one"]\nenabled = false\n'
        "[profiles.x]\nenabled = false\n",
        encoding="utf-8",
    )
    (tmp_path / "opencode.jsonc").write_text(
        '{\n  // mine\n  "mcp": {"servers": {"context7": {"type": "remote",},},},\n}\n',
        encoding="utf-8",
    )
    files = (
        f"{tmp_path}/settings.json#mcpServers",
        f"{tmp_path}/config.toml#toml",
        "{cwd}/opencode.jsonc#mcp.servers",
        "{cwd}/opencode.jsonc#mcp",
        f"{tmp_path}/missing.json#mcpServers",
    )
    found = overhead.configured(files, str(tmp_path))
    assert sorted(found) == ["context7", "docs", "github"]
    assert sorted(overhead.configured(files)) == ["docs", "github"]  # no project: no {cwd} files


@pytest.mark.parametrize(
    "line",
    [
        '{"name": "mcp__github__create_issue"}',  # Claude Code, Codex
        '{"invocation": {"server": "github", "tool": "x"}}',  # Codex's MCP call event
        '{"name": "list_issues", "displayName": "list_issues (github MCP Server)"}',  # Gemini
        '{"tool": "github_list_issues"}',  # opencode
        '{"name": "mcp_github_list"}',
    ],
)
def test_a_server_whose_tools_a_log_names_is_called(tmp_path, line):
    log = tmp_path / "s.jsonl"
    log.write_text(line + "\n", encoding="utf-8")
    servers = {"github": "x", "linear": "x"}
    assert overhead.never_called(servers, [str(log)]) == ["linear"]


def test_no_evidence_flags_nothing_and_any_mcp_call_counts_for_all(tmp_path):
    servers = {"github": "x"}
    assert overhead.never_called(servers, []) == []
    assert overhead.never_called(servers, [str(tmp_path / "gone.jsonl")]) == []
    log = tmp_path / "turns.jsonl"
    log.write_text('{"k": "t", "n": 10}\n', encoding="utf-8")
    assert overhead.never_called(servers, [str(log)], r'"mcp": true') == ["github"]
    log.write_text('{"k": "t", "n": 10, "mcp": true}\n', encoding="utf-8")
    assert overhead.never_called(servers, [str(log)], r'"mcp": true') == []


def _diag(**kw) -> doctor.Diagnosis:
    sessions = [f"/logs/{x}.jsonl" for x in "abc"]
    worst, ranked = calls.rank([p for s in sessions for p in _prompts(s)], 0)
    return doctor.build(7, worst, ranked, **kw)


def test_the_report_names_the_parts_and_what_to_turn_off():
    starts = [_start(f"/logs/{x}.jsonl") for x in "abc"]
    d = _diag(starts=starts, called=({"claude_ai_docs"}, {"pptx", "doctor"}))
    text = " ".join(doctor.structure_fixes(d))
    assert "In a typical session it is: system prompt ~8k; skill list ~5k" in text
    assert "1 MCP server loaded but never called in 7 days: claude.ai Gmail (~500)" in text
    assert "/mcp" in text
    assert "1 skill of the 3 listed never used in 7 days: adr" in text


def test_the_report_names_servers_set_up_but_never_called(tmp_path):
    cfg = tmp_path / ".gemini" / "settings.json"
    cfg.parent.mkdir()
    cfg.write_text(json.dumps({"mcpServers": {"github": {}}}), encoding="utf-8")
    log = tmp_path / "s.jsonl"
    log.write_text("{}\n", encoding="utf-8")
    surface.use(
        surface.Surface(
            name="Gemini CLI",
            model="Gemini",
            slug="gemini-cli",
            default_model="gemini-3-pro",
            mcp_files=("{cwd}/.gemini/settings.json#mcpServers",),
            mcp_off="run gemini mcp disable {name}",
        )
    )
    d = _diag(logs=[str(log)], cwd=str(tmp_path))
    assert d.unused_config == ["github"]
    text = " ".join(doctor.structure_fixes(d))
    assert "1 MCP server set up but never called in 7 days: github." in text
    assert "Gemini CLI sends every tool definition of it with every call." in text
    assert "To turn it off, run gemini mcp disable github." in text


def test_a_loose_rule_counts_any_mention_of_the_server(tmp_path):
    log = tmp_path / "events.jsonl"
    log.write_text('{"toolName": "x", "mcpServerName": "github"}\n', encoding="utf-8")
    servers = {"github": "x", "git": "x", "linear": "x"}
    assert overhead.never_called(servers, [str(log)], "{name}") == ["git", "linear"]


def test_one_server_under_two_names_is_called_if_either_was():
    """A connector shows as ``claude.ai Gmail`` in some sessions and by its id (named ``Gmail``
    in its instructions) in others; ``-`` and ``_`` spell one server."""
    sessions = [f"/logs/{x}.jsonl" for x in "abc"]
    uid = overhead.key("e052b89a-26f4-47fd-bc1e-dc33c07c0726")  # as the scan stores it
    starts = [
        overhead.Start(
            s,
            servers={"claude_ai_gmail": 2_000, uid: 2_000, "social_scraper": 400, "notion": 800},
            skills={"ship-local": 0},
            names={"claude_ai_gmail": "claude.ai Gmail", uid: "Gmail"},
        )
        for s in sessions
    ]
    prompts = [p for s in sessions for p in _prompts(s)]
    called = {uid, overhead.key("social-scraper")}
    found = overhead.unused(starts, prompts, called, set())
    assert [(u.kind, u.name) for u in found] == [("server", "notion")]  # a skill of size 0 too


def test_a_connector_under_its_id_and_its_claude_ai_name_is_one_server():
    """Some sessions load Gmail as ``claude.ai Gmail``, others by its id, one without the
    instructions that name it; none called it."""
    uid = overhead.key("e052b89a-26f4-47fd-bc1e-dc33c07c0726")
    starts = [
        overhead.Start(f"/logs/{x}.jsonl", servers={k: 2_000}, names={k: n})
        for x, (k, n) in zip(
            "abcd",
            [(uid, "Gmail"), (uid, uid), ("claude_ai_gmail", "claude.ai Gmail")] * 2,
        )
    ]
    found = overhead.unused(starts, [], set(), set())
    assert [(u.name, u.sessions, u.tokens) for u in found] == [("Gmail", 4, 500)]


def test_an_unused_server_carries_every_name_it_was_logged_under():
    uid = "e052b89a-26f4-47fd-bc1e-dc33c07c0726"
    seen = [
        (overhead.key(uid), "Gmail", {uid}),
        ("claude_ai_gmail", "claude.ai Gmail", {"claude.ai Gmail", "claude_ai_Gmail"}),
        ("notion", "notion", {"notion"}),
    ]
    starts = [
        overhead.Start(f"/logs/{x}.jsonl", servers={k: 2_000}, names={k: n}, raw={k: raw})
        for x in "abc"
        for k, n, raw in seen
    ]
    found = {u.name: u.aliases for u in overhead.unused(starts, [], set(), set())}
    assert found == {"Gmail": ("claude.ai Gmail", "claude_ai_Gmail", uid), "notion": ()}
