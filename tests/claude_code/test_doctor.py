"""Claude Code plugin: transcript reading, pricing and /tokenops:doctor."""

from __future__ import annotations

import importlib.util
import json
import pathlib
import re
import sys
import time

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "integrations" / "claude-code" / "scripts"))

from tokenops_cc.cost import breakdown  # noqa: E402
from tokenops_cc.doctor import diagnose, render  # noqa: E402
from tokenops_cc.prices import price_for, usage_cost  # noqa: E402
from tokenops_cc.transcript import TranscriptState, update  # noqa: E402


def _assistant(mid, ts="2026-11-26T10:00:00Z", out=100, w1h=0, model="claude-opus-5-5"):
    usage = {
        "input_tokens": 10,
        "output_tokens": out,
        "cache_read_input_tokens": 1000,
        "cache_creation_input_tokens": w1h,
        "cache_creation": {"ephemeral_5m_input_tokens": 0, "ephemeral_1h_input_tokens": w1h},
    }
    return {
        "type": "assistant",
        "timestamp": ts,
        "version": "2.1.320",
        "message": {"id": mid, "model": model, "usage": usage},
    }


def _write(path: pathlib.Path, lines: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(x) + "\n" for x in lines), encoding="utf-8")


def test_prices_match_the_framework_price_book():
    spec = importlib.util.spec_from_file_location(
        "sync", ROOT / "scripts" / "sync-agent-plugins.py"
    )
    sync = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sync)
    assert not sync.stale(), (
        "prices or core copies are stale: run python scripts/sync-agent-plugins.py"
    )


def test_cost_of_cache_writes_and_unknown_models():
    one_hour = {"cache_creation_input_tokens": 1_000_000}
    one_hour["cache_creation"] = {"ephemeral_1h_input_tokens": 1_000_000}
    assert usage_cost("claude-opus-5-5", one_hour)[0] == pytest.approx(8.0)  # 2x $4 input
    assert usage_cost("claude-opus-5-5", {"cache_creation_input_tokens": 1_000_000})[0] == (
        pytest.approx(5.0)  # untyped writes count as 5-minute: 1.25x
    )
    assert price_for("claude-haiku-4-5-20251001")[1]
    assert not price_for("some-future-model")[1]


def test_reader_keeps_last_line_per_response_and_reads_subagents(tmp_path):
    main = tmp_path / "s.jsonl"
    _write(main, [_assistant("m1", out=50), _assistant("m1", out=120), _assistant("m2")])
    _write(tmp_path / "s" / "subagents" / "a.jsonl", [_assistant("m3", model="claude-haiku-5-5")])
    state = TranscriptState()
    assert update(state, str(main)) == 3
    assert state.responses["m1"].usage["output_tokens"] == 120
    assert breakdown(state.responses.values())["subagent_responses"] == 1
    with main.open("a", encoding="utf-8") as f:
        f.write('{"type": "assistant", "message": {"id": "m4"')  # half-written line
    assert update(state, str(main)) == 0


def test_doctor_prices_rebuys_after_breaks(tmp_path):
    _write(
        tmp_path / "p" / "s.jsonl",
        [
            _assistant("m1", "2026-11-26T10:00:00Z", w1h=30_000),
            _assistant("m2", "2026-11-26T10:01:00Z"),
            _assistant("m3", "2026-11-26T12:30:00Z", w1h=200_000),  # back after 2.5 h
            _assistant("m4", "2026-11-26T12:31:00Z"),
        ],
    )
    d = diagnose(str(tmp_path), days=36500)
    assert (d.sessions, d.rebuys) == (1, 1)
    assert d.rebuy_usd == pytest.approx(200_000 * 4.0 * 2.0 / 1e6)
    text = render(d)
    assert "First message after a break" in text and "/compact" in text
    # one number for breaks: the headline and the usage row agree
    share = f"{100 * d.rebuy_usd / d.cost['cost_usd']:.0f}%"
    assert f"{share} of your Claude usage went to the first message after a break" in text
    assert re.search(rf"{share}\s+First message after a break", text)


def test_doctor_counts_a_forked_session_once(tmp_path):
    parent = [
        _assistant("m1", "2026-11-26T10:00:00Z", w1h=30_000),
        _assistant("m2", "2026-11-26T10:01:00Z"),
        _assistant("m3", "2026-11-26T12:30:00Z", w1h=200_000),  # back after 2.5 h
    ]
    _write(tmp_path / "p" / "parent.jsonl", parent)
    alone = diagnose(str(tmp_path), days=36500)
    # A fork copies the parent's history, then adds its own responses.
    fork = parent + [_assistant(f"f{i}", f"2026-11-26T13:0{i}:00Z") for i in range(3)]
    _write(tmp_path / "q" / "fork.jsonl", fork)
    d = diagnose(str(tmp_path), days=36500)
    assert d.sessions == 2
    assert d.rebuys == alone.rebuys == 1
    assert d.cost["responses"] == alone.cost["responses"] + 3


def test_cli_runs_the_doctor_by_default(tmp_path, monkeypatch, capsys):
    import tokenops_cli

    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    tokenops_cli.main(["--days", "3", "--color", "never"])
    assert "No Claude Code usage found in the last 3 days." in capsys.readouterr().out


@pytest.mark.parametrize(
    "typed, days, card",
    [([], 7, None), (["30"], 30, None), (["--card"], 7, ""), (["30", "--card"], 30, "")],
)
def test_what_the_slash_command_passes_on_is_understood(monkeypatch, typed, days, card):
    """doctor.md runs ``tokenops doctor $ARGUMENTS --format markdown``."""
    text = (ROOT / "integrations" / "claude-code" / "commands" / "doctor.md").read_text(
        encoding="utf-8"
    )
    assert "tokenops doctor $ARGUMENTS --format markdown" in text
    from tokenops_core import card as cards
    from tokenops_core import cli, doctor

    seen, written = [], []
    monkeypatch.setattr(cards, "write", lambda d, target="": written.append(target) or "")
    monkeypatch.setattr(cli, "render", lambda *a, **k: "")

    def diagnose(n, top):
        seen.append(n)
        return doctor.build(n, [], [], 0, 0, None, [])

    cli.main(["doctor", *typed, "--color", "never"], diagnose, list)
    assert seen == [days] and written == ([] if card is None else [card])


def test_commands_have_no_braced_variable():
    """Claude Code refuses to run a command's shell line that has one ("can't be checked")."""
    for path in (ROOT / "integrations" / "claude-code" / "commands").glob("*.md"):
        assert "${" not in path.read_text(encoding="utf-8"), path.name


def _tool(mid, ts, name, args, tid, result, w1h=0):
    line = _assistant(mid, ts, w1h=w1h)
    line["message"]["content"] = [{"type": "tool_use", "id": tid, "name": name, "input": args}]
    reply = {"type": "tool_result", "tool_use_id": tid, "content": result}
    return [line, {"type": "user", "timestamp": ts, "message": {"content": [reply]}}]


def test_doctor_counts_tools_and_files_read_again_unchanged(tmp_path):
    read = {"file_path": "/src/app.py"}
    lines = _tool("m1", "2026-11-26T10:00:00Z", "Read", read, "t1", "x" * 5000, w1h=30_000)
    lines += _tool("m2", "2026-11-26T10:00:10Z", "Read", read, "t2", "x" * 5000)  # again
    lines += _tool("m3", "2026-11-26T10:00:20Z", "Edit", read, "t3", "ok")
    lines += _tool("m4", "2026-11-26T10:00:30Z", "Read", read, "t4", "x" * 5000)  # changed: fine
    lines += _tool("m5", "2026-11-26T10:00:40Z", "Bash", {"command": "ls"}, "t5", "a\nb")
    _write(tmp_path / "p" / "s.jsonl", lines)
    d = diagnose(str(tmp_path), days=36500)
    assert d.tool_calls == {"Read": 3, "Edit": 1, "Bash": 1}
    assert (d.reread_files, d.reread_chars) == (1, 5000)


def test_cli_shows_one_session(tmp_path, monkeypatch, capsys):
    import tokenops_cli

    now = time.time()
    for name, hours in (("aaaaaaaa-0001", 5), ("bbbbbbbb-0002", 1)):
        ts = [
            time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - hours * 3600 + i)) for i in (0, 9)
        ]
        _write(
            tmp_path / "projects" / "p" / f"{name}.jsonl",
            [_assistant(f"{name}1", ts[0], w1h=30_000), _assistant(f"{name}2", ts[1])],
        )
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    monkeypatch.setenv("TOKENOPS_DATA", str(tmp_path / "data"))
    tokenops_cli.main(["--color", "never"])
    out = capsys.readouterr().out
    assert "Your most expensive sessions" in out and "--session" in out
    tokenops_cli.main(["--session", "last", "--color", "never"])
    out = capsys.readouterr().out
    assert "session bbb-0002 from" in out  # the last 8 characters of the log's name
    tokenops_cli.main(["--session", "zzz", "--color", "never"])
    assert "No single session matches 'zzz'" in capsys.readouterr().out


def _start_lines(sid: str, ts: str) -> list[dict]:
    """What a session loads before its first reply, as Claude Code logs it."""

    def att(a):
        return {"type": "attachment", "timestamp": ts, "attachment": a}

    gmail = "mcp__claude_ai_Gmail__send: Send an email from your account."
    gmail += "x" * (2_000 - len(gmail))
    docs = "mcp__claude_ai_Docs__read: Read a document." + "x" * 960
    side = "mcp__ccd_sidebar__open: Open the sidebar." + "x" * 960
    registry = "mcp__mcp-registry__search: Search connectors." + "x" * 960
    listing = "- adr: Write an ADR." + "x" * 780 + "\n- pptx: Make slides." + "x" * 380
    return [
        att({"type": "prompt_snapshot", "systemPrompt": ["x" * 31_998]}),
        att({"type": "skill_listing", "content": listing, "names": ["adr", "pptx"]}),
        att(
            {
                "type": "deferred_tools_delta",
                "addedNames": [x.split(":")[0] for x in (gmail, docs, side, registry)],
                "addedLines": [gmail, docs, side, registry],
            }
        ),
        att(
            {
                "type": "mcp_instructions_delta",
                "addedNames": ["claude.ai Gmail"],
                "addedBlocks": ["## claude.ai Gmail\n" + "y" * 1_981],
            }
        ),
        {
            "type": "user",
            "timestamp": ts,
            "message": {"content": "<command-name>/pptx</command-name>"},
        },
    ]


def test_doctor_names_the_start_and_servers_and_skills_never_used(tmp_path):
    for n, sid in enumerate(("aaaa", "bbbb", "cccc")):
        ts = f"2026-11-26T1{n}:00:00Z"
        lines = _start_lines(sid, ts)
        for i in range(4):
            lines.append(_assistant(f"{sid}{i}", f"2026-11-26T1{n}:00:{10 + i}Z", w1h=0))
        call = {"type": "tool_use", "id": f"{sid}t", "name": "mcp__claude_ai_Docs__read"}
        lines.append({"type": "assistant", "message": {"id": f"{sid}x", "content": [call]}})
        _write(tmp_path / "p" / f"{sid}.jsonl", lines)
    d = diagnose(str(tmp_path), days=36500)
    assert ("system prompt", 8_000) in d.start and ("skill list", 300) in d.start
    assert [(u.kind, u.name, u.tokens) for u in d.unused] == [
        ("server", "claude.ai Gmail", 1_000),  # its tool names and its instructions
        ("skill", "adr", 200),
    ]  # Docs was called, pptx typed as a command, and the app's own sidebar cannot be turned off
    assert d.unused[0].aliases == ("claude_ai_Gmail",)  # as its tool names spell it
    assert d.skills_listed == 2


def test_a_connector_added_by_id_is_shown_by_the_name_in_its_instructions(tmp_path):
    uid = "e052b89a-26f4-47fd-bc1e-dc33c07c0726"
    for n, sid in enumerate(("aaaa", "bbbb", "cccc")):
        ts = f"2026-11-26T1{n}:00:00Z"
        block = 'This connector is named "Gmail", whatever its own instructions below say.'
        lines = [
            {
                "type": "attachment",
                "timestamp": ts,
                "attachment": {
                    "type": "mcp_instructions_delta",
                    "addedNames": [uid],
                    "addedBlocks": [block + "y" * 2_000],
                },
            }
        ]
        for i in range(4):
            lines.append(_assistant(f"{sid}{i}", f"2026-11-26T1{n}:00:{10 + i}Z", w1h=0))
        _write(tmp_path / "p" / f"{sid}.jsonl", lines)
    d = diagnose(str(tmp_path), days=36500)
    assert [(u.kind, u.name) for u in d.unused] == [("server", "Gmail")]


def test_a_server_the_log_marks_as_the_apps_own_is_not_flagged(tmp_path):
    """Only the session that called it says whose it is; the others list it by its id."""
    app, mine = "9d2c4a71-6b3e-4f58-a1c9-7e5b0d8f3a26", "e052b89a-26f4-47fd-bc1e-dc33c07c0726"
    visualize = "6f616b42-0ed8-571e-823f-ee4aca6b7ce9"  # known by its id, no record needed
    for n, sid in enumerate(("aaaa", "bbbb", "cccc")):
        ts = f"2026-11-26T1{n}:00:00Z"
        tools = [f"mcp__{x}__run" for x in (app, mine, visualize)]
        loaded = {
            "type": "deferred_tools_delta",
            "addedNames": tools,
            "addedLines": [t + "x" * 2_000 for t in tools],
        }
        lines = [{"type": "attachment", "timestamp": ts, "attachment": loaded}]
        lines += [_assistant(f"{sid}{i}", f"2026-11-26T1{n}:00:{10 + i}Z") for i in range(4)]
        if sid == "cccc":
            servers = [
                {"type": "anthropic", "id": app},
                {"type": "claude_ai_connector", "id": mine},
                None,
            ]
            lines.append({"type": "data-flow-records", "records": [{"server": s} for s in servers]})
        _write(tmp_path / "p" / f"{sid}.jsonl", lines)
    d = diagnose(str(tmp_path), days=36500)
    assert [u.name for u in d.unused if u.kind == "server"] == [mine]
