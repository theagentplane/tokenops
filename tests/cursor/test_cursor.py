"""Cursor plugin: the ledger the hooks write, pricing it per turn, the doctor and saver hooks."""

from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys
import time

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
EXT = ROOT / "integrations" / "cursor"
FAKE_RTK = ROOT / "tests" / "claude_code" / "fake_rtk.py"
MODS = ("tokenops_core", "tokenops_engine", "tokenops_cursor", "tokenops_cli")


@pytest.fixture(autouse=True)
def plugin(tmp_path, monkeypatch):
    """Import the plugin's copy of the core, fresh for each test."""
    for name in list(sys.modules):
        if name.startswith(MODS):
            del sys.modules[name]
    monkeypatch.syspath_prepend(str(EXT / "scripts"))
    monkeypatch.setenv("TOKENOPS_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("TOKENOPS_CURSOR_HOME", str(tmp_path / ".cursor"))
    monkeypatch.setenv("TOKENOPS_GROK_HOME", str(tmp_path / ".grok"))
    monkeypatch.delenv("TOKENOPS_RTK", raising=False)
    yield
    for name in list(sys.modules):
        if name.startswith(MODS):
            del sys.modules[name]


def _base(gen="g1", conv="c1", model="claude-4.5-sonnet-thinking", **more) -> dict:
    return {
        "conversation_id": conv,
        "generation_id": gen,
        "model": model,
        "workspace_roots": ["C:\\work\\shop"],
        **more,
    }


def _turn(hooks, monkeypatch, at, gen, prompt, inp, read=0, write=0, out=100, tools=0, **kw):
    """One turn as Cursor's hooks would report it, with the clock at ``at``."""
    monkeypatch.setattr(time, "time", lambda: at)
    hooks.before_submit_prompt(_base(gen, prompt=prompt, **kw))
    for i in range(tools):
        out_json = json.dumps({"output": "x" * 400})
        hooks.post_tool_use(
            _base(
                gen,
                tool_name="Shell",
                tool_input={"command": "git status"},
                tool_output=out_json,
                **kw,
            )
        )
    monkeypatch.setattr(time, "time", lambda: at + 30)
    tokens = {
        "input_tokens": inp,
        "output_tokens": out,
        "cache_read_tokens": read,
        "cache_write_tokens": write,
    }
    hooks.turn_usage(_base(gen, text="done", **tokens, **kw))  # afterAgentResponse
    hooks.turn_usage(_base(gen, status="completed", loop_count=0, **tokens, **kw))  # stop


def test_model_names_match_the_price_table():
    from tokenops_cursor.ledger import model_id

    assert model_id("claude-4.5-sonnet-thinking") == "claude-sonnet-4-5"
    assert model_id("claude-opus-5.5") == "claude-opus-5-5"
    assert model_id("claude-5-opus-high") == "claude-opus-5"
    assert model_id("gpt-6-sol") == "gpt-6-sol"
    assert model_id("composer-2") == "composer-2"
    assert model_id("Composer-2-5-Fast") == "composer-2.5-fast"
    assert model_id("cursor-composer-2-5") == "composer-2.5"
    assert model_id("grok-4.7-high") == "grok-4.7"
    assert model_id("grok-4-7-fast") == "grok-4.7-fast"
    assert model_id("grok-4.7-fast-500k") == "grok-4.7-500k-fast"
    assert model_id("muse-wonder") == "muse-wonder"  # no price: priced at the default and flagged


@pytest.mark.parametrize(
    "name, rate",
    [
        ("composer-2.5", (0.5, 0.2, 2.5)),
        ("composer-2.5-fast", (3.0, 0.5, 15.0)),
        ("grok-4.7", (2.0, 0.5, 6.0)),
        ("grok-4.7-fast", (4.0, 1.0, 12.0)),
        ("grok-4.7-500k-fast", (6.0, 1.5, 18.0)),
        ("grok-4.5-fast", (4.0, 1.0, 18.0)),
    ],
)
def test_grok_build_models_have_their_own_prices(name, rate):
    from tokenops_core.prices import price_for
    from tokenops_cursor.ledger import model_id

    row, known = price_for(model_id(name))
    assert known and (row["input"], row["cache_read"], row["output"]) == rate


def test_grok_cache_writes_are_plain_input(monkeypatch):
    from tokenops_core.prices import price_for
    from tokenops_cursor import hooks, ledger

    now = time.time()
    _turn(
        hooks,
        monkeypatch,
        now - 600,
        "g1",
        "hi",
        50_000,
        read=30_000,
        write=10_000,
        out=800,
        model="grok-4.7",
    )
    monkeypatch.setattr(time, "time", lambda: now)
    [c] = ledger.calls(ledger.read()["c1"])
    rate, known = price_for("grok-4.7")
    assert known and c.model == "grok-4.7"
    want = (20_000 * rate["input"] + 30_000 * rate["cache_read"] + 800 * rate["output"]) / 1e6
    assert c.cost == pytest.approx(want)


def test_a_turn_is_counted_once_and_priced(monkeypatch):
    from tokenops_core.prices import price_for
    from tokenops_cursor import hooks, ledger

    now = time.time()
    _turn(
        hooks,
        monkeypatch,
        now - 600,
        "g1",
        "add the cart page",
        50_000,
        read=30_000,
        write=10_000,
        out=800,
        tools=2,
    )
    monkeypatch.setattr(time, "time", lambda: now)
    conv = ledger.read()["c1"]
    [p] = ledger.prompts(conv)
    [c] = p.calls  # afterAgentResponse and stop both carried it: one turn
    assert p.text == "add the cart page" and p.project == "shop"
    assert c.model == "claude-sonnet-4-5" and c.n == 3  # 2 tool calls + the answer
    assert c.ctx == 50_000 // 3
    rate = price_for("claude-sonnet-4-5")[0]
    from tokenops_core.prices import CACHE_WRITE_5M

    want = (
        10_000 * rate["input"]
        + 30_000 * rate["cache_read"]
        + 10_000 * CACHE_WRITE_5M * rate["input"]
        + 800 * rate["output"]
    ) / 1e6
    assert c.cost == pytest.approx(want)
    assert (conv.tool_chars, conv.rtk_chars) == (800, 800)


def test_cli_turns_without_tokens_are_not_counted(monkeypatch):
    from tokenops_cursor import hooks, ledger

    hooks.before_submit_prompt(_base(prompt="hi"))
    hooks.turn_usage(_base(status="completed"))  # cursor-agent -p: no token fields
    assert ledger.prompts(ledger.read()["c1"]) == []


def test_gap_is_idle_time_and_an_expired_cache_is_found(monkeypatch):
    from tokenops_core.calls import rank
    from tokenops_cursor import hooks, ledger

    now = time.time()
    _turn(hooks, monkeypatch, now - 4000, "g1", "start", 120_000, read=0, write=110_000)
    # back 50 minutes later: the whole conversation is written to the cache again
    _turn(hooks, monkeypatch, now - 970, "g2", "carry on", 125_000, read=0, write=120_000)
    monkeypatch.setattr(time, "time", lambda: now)
    calls = ledger.calls(ledger.read()["c1"])
    assert calls[1].gap == pytest.approx(4000 - 970 - 30)  # prompt sent minus previous turn's end
    worst, _ = rank(ledger.prompts(ledger.read()["c1"]), now - 86400)
    assert worst[0].text == "carry on" and worst[0].cause == "CACHE EXPIRED"


def test_doctor_report_names_cursor_commands(monkeypatch):
    import tokenops_cli
    from tokenops_core.doctor import render
    from tokenops_cursor import hooks

    _turn(hooks, monkeypatch, time.time() - 60, "g1", "add the cart page", 120_000, tools=4)
    text = render(tokenops_cli.diagnose(7, 3))
    assert "Why am I hitting my limit?" in text and "add the cart page" in text
    assert "/tokenops-saver on" in text and "5 model calls" in text


def test_sessions_table_counts_a_turns_model_calls(monkeypatch):
    from tokenops_core.checks import by_session
    from tokenops_cursor import hooks, ledger

    _turn(hooks, monkeypatch, time.time() - 60, "g1", "add the cart page", 20_000, tools=4)
    [row] = by_session(ledger.prompts(ledger.read()["c1"]))
    assert (row.calls, row.prompts) == (5, 1)  # 4 tool calls + the answer, in one ledger record


def test_uncached_input_is_new_input_without_cache_writes(monkeypatch):
    from tokenops_core.calls import rank
    from tokenops_cursor import hooks, ledger

    _turn(hooks, monkeypatch, time.time() - 60, "g1", "hi", 57_000, read=13_000, model="grok-4.7")
    [p], _ = rank(ledger.prompts(ledger.read()["c1"]), 0)
    assert p.cause == "BIG NEW INPUT" and p.detail == ["44k new tokens entered the context"]


def test_a_command_rtk_rewrote_still_counts_as_rtk_output():
    from tokenops_cursor.ledger import is_rtk

    assert is_rtk("git status") and is_rtk("rtk git status")
    assert not is_rtk("rtk") and not is_rtk("Get-Date") and not is_rtk("")


def test_rtk_rewrites_the_shell_tool_input(monkeypatch):
    from tokenops_core import settings
    from tokenops_cursor import hooks

    monkeypatch.setenv("TOKENOPS_RTK", f'"{sys.executable}" "{FAKE_RTK}"')
    settings.save_config({"saver": True, "savers": {"rtk": "on"}})
    args = {"command": "git status", "working_directory": "C:\\work"}
    out = hooks.pre_tool_use(_base(tool_name="Shell", tool_input=args))
    assert out == {"updated_input": {**args, "command": "rtk git status"}}
    assert "permission" not in out  # the user's own allow and deny rules still apply
    assert hooks.pre_tool_use(_base(tool_name="Read", tool_input={"path": "a.py"})) is None


def test_big_mcp_output_is_trimmed_and_others_get_a_note():
    from tokenops_core import settings
    from tokenops_cursor import hooks

    settings.save_config({"saver": True})
    text = "\n".join(f"line {i} " + "word " * 20 for i in range(4000))
    mcp = {"content": [{"type": "text", "text": text}]}
    out = hooks.post_tool_use(
        _base(tool_name="MCP:fetch", tool_input={}, tool_output=json.dumps(mcp))
    )
    new = out["updated_mcp_tool_output"]["content"][0]["text"]
    assert len(new) < len(text) / 4 and "TokenOps trimmed" in new
    out = hooks.post_tool_use(
        _base(
            "g2",
            tool_name="Shell",
            tool_input={"command": "cat big.log"},
            tool_output=json.dumps({"output": text}),
        )
    )
    assert "updated_mcp_tool_output" not in out  # Cursor only lets a hook replace MCP results
    assert "very large" in out["additional_context"]


def test_resume_guard_holds_the_prompt_after_the_cache_expired(monkeypatch):
    from tokenops_core import settings
    from tokenops_cursor import hooks, ledger

    settings.save_config({"saver": True})
    now = time.time()
    _turn(hooks, monkeypatch, now - 7200, "g1", "start", 300_000, read=200_000, write=90_000)
    monkeypatch.setattr(time, "time", lambda: now)
    held = hooks.before_submit_prompt(_base("g2", prompt="carry on"))
    assert held["continue"] is False and "TokenOps" in held["user_message"]
    texts = [t.text for t in ledger.read()["c1"].turns]
    assert texts == ["start"]  # a held prompt is not a turn
    assert hooks.before_submit_prompt(_base("g3", prompt="carry on")) is None  # sent again: goes


def test_saver_off_does_nothing():
    from tokenops_cursor import hooks

    text = "x" * 200_000
    payload = _base(tool_name="MCP:fetch", tool_input={}, tool_output=json.dumps({"output": text}))
    assert hooks.post_tool_use(payload) is None
    assert hooks.before_submit_prompt(_base(prompt="hi")) is None


def test_saver_eval_reads_a_conversation_from_the_ledger(monkeypatch):
    import tokenops_cli
    from tokenops_cursor import hooks

    _turn(hooks, monkeypatch, time.time() - 60, "g1", "one", 20_000, tools=1)
    s = tokenops_cli.session_usage("c1")
    assert s is not None and s.prompts == 1 and s.cost > 0
    assert tokenops_cli.session_usage("nope") is None


def test_hook_entry_point_fails_open():
    for event in ("preToolUse", "beforeSubmitPrompt", "stop"):
        r = subprocess.run(
            [sys.executable, str(EXT / "scripts" / "tokenops_hook.py"), event],
            input="not json",
            capture_output=True,
            text=True,
        )
        assert (r.returncode, r.stdout) == (0, "")  # exit 2 or bad JSON would block the action


def test_hook_entry_point_records_usage(tmp_path):
    payload = _base(input_tokens=1000, output_tokens=10, cache_read_tokens=900)
    r = subprocess.run(
        [sys.executable, str(EXT / "scripts" / "tokenops_hook.py"), "stop"],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        env={**os.environ, "TOKENOPS_DATA": str(tmp_path / "d")},
    )
    assert (r.returncode, r.stdout) == (0, "")
    row = json.loads((tmp_path / "d" / "turns.jsonl").read_text(encoding="utf-8"))
    assert (row["k"], row["in"], row["cr"], row["c"]) == ("u", 1000, 900, "c1")


def test_hook_entry_point_accepts_a_byte_order_mark(tmp_path):
    """Windows PowerShell 5.1 can put a UTF-8 byte order mark before what it pipes to a program."""
    payload = _base(input_tokens=1000, output_tokens=10)
    r = subprocess.run(
        [sys.executable, str(EXT / "scripts" / "tokenops_hook.py"), "stop"],
        input=b"\xef\xbb\xbf" + json.dumps(payload).encode("utf-8"),
        capture_output=True,
        env={**os.environ, "TOKENOPS_DATA": str(tmp_path / "d")},
    )
    assert (r.returncode, r.stdout) == (0, b"")
    assert (tmp_path / "d" / "turns.jsonl").is_file()


def test_manifest_hooks_and_skills():
    manifest = json.loads((EXT / ".cursor-plugin" / "plugin.json").read_text(encoding="utf-8"))
    assert manifest["name"] == "tokenops" and manifest["skills"] == "./skills/"
    assert (EXT / manifest["logo"]).is_file()
    hooks = json.loads((EXT / manifest["hooks"]).read_text(encoding="utf-8"))
    assert hooks["version"] == 1
    assert set(hooks["hooks"]) == {
        "sessionStart",
        "beforeSubmitPrompt",
        "preToolUse",
        "postToolUse",
        "afterAgentResponse",
        "stop",
    }
    for event, entries in hooks["hooks"].items():
        # One command for every OS: sh runs bin/tokenops, PowerShell picks bin/tokenops.cmd.
        assert [e["command"] for e in entries] == [f"./bin/tokenops hook {event}"]
    assert hooks["hooks"]["preToolUse"][0]["matcher"] == "Shell"
    for name in ("tokenops-doctor", "tokenops-saver", "tokenops-prices"):
        skill = (EXT / "skills" / name / "SKILL.md").read_text(encoding="utf-8")
        assert f"name: {name}" in skill and "SKILL_DIR/../../bin/tokenops.cmd" in skill
    cmd = (EXT / "bin" / "tokenops.cmd").read_bytes()
    assert b"\r\n" in cmd and b"if defined HOOK exit /b 0" in cmd
    sh = (EXT / "bin" / "tokenops").read_bytes()
    assert sh.startswith(b"#!/bin/sh\n") and b"\r\n" not in sh and b"|| true" in sh


@pytest.mark.skipif(os.name == "nt", reason="the sh launcher is for macOS and Linux")
def test_sh_launcher_runs_a_hook_and_always_exits_0(tmp_path):
    env = {**os.environ, "TOKENOPS_DATA": str(tmp_path / "d")}
    r = subprocess.run(
        ["./bin/tokenops", "hook", "preToolUse"], cwd=EXT, input=b"{", capture_output=True, env=env
    )
    assert (r.returncode, r.stdout) == (0, b"")


def test_mcp_servers_set_up_are_unused_until_any_mcp_tool_is_called(tmp_path, monkeypatch):
    import tokenops_cli
    from tokenops_cursor import hooks

    cfg = tmp_path / ".cursor" / "mcp.json"
    cfg.parent.mkdir(parents=True, exist_ok=True)
    cfg.write_text(json.dumps({"mcpServers": {"linear": {"url": "x"}}}), encoding="utf-8")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    now = time.time()
    _turn(hooks, monkeypatch, now - 60, "g1", "fix it", 40_000, tools=1)
    assert tokenops_cli.diagnose(7, 3).unused_config == ["linear"]
    mcp = json.dumps({"content": [{"type": "text", "text": "ok"}]})
    hooks.post_tool_use(_base("g1", tool_name="MCP:list_issues", tool_input={}, tool_output=mcp))
    assert tokenops_cli.diagnose(7, 3).unused_config == []  # Cursor's log can't say which server


def _hook(event, *words, cwd=None, env=None, payload=None):
    return subprocess.run(
        [sys.executable, str(EXT / "scripts" / "tokenops_hook.py"), event, *words],
        input=json.dumps(payload or _base(input_tokens=1000, output_tokens=10)),
        capture_output=True,
        text=True,
        env={**os.environ, **(env or {})},
    )


def test_user_hooks_are_added_once_and_keep_the_users_own(tmp_path):
    """Cursor's new app runs the hooks in ~/.cursor/hooks.json only, never a plugin's."""
    from tokenops_cursor import user_hooks

    file = tmp_path / ".cursor" / "hooks.json"
    file.parent.mkdir(parents=True)
    mine = {"command": "./mine.sh"}
    file.write_text(json.dumps({"version": 1, "hooks": {"stop": [mine], "sessionEnd": [mine]}}))
    added = user_hooks.install()
    assert "Added TokenOps' hooks" in added
    hooks = json.loads(file.read_text(encoding="utf-8"))["hooks"]
    assert hooks["stop"][0] == mine and hooks["sessionEnd"] == [mine]
    plugin = json.loads((EXT / "hooks" / "hooks.json").read_text(encoding="utf-8"))["hooks"]
    assert set(hooks) == {*plugin, "sessionEnd"}
    for event in plugin:
        ours = hooks[event][-1]
        assert ours["command"].endswith(f" hook {event} user") and ours["timeout"] == 10
        assert user_hooks.covers(event)
    assert hooks["preToolUse"][0]["matcher"] == "Shell"
    before = file.read_bytes()
    again = user_hooks.install()
    assert again == "" and file.read_bytes() == before
    removed = user_hooks.remove()
    assert "Took TokenOps' hooks out" in removed
    kept = json.loads(file.read_text(encoding="utf-8"))["hooks"]
    assert kept == {"stop": [mine], "sessionEnd": [mine]}
    removed = user_hooks.remove()
    assert "has no hooks" in removed


def test_user_hooks_of_a_moved_plugin_are_replaced(tmp_path):
    from tokenops_cursor import user_hooks

    file = tmp_path / ".cursor" / "hooks.json"
    file.parent.mkdir(parents=True)
    old = {"command": "& 'C:/old one/bin/tokenops.cmd' hook stop user"}
    file.write_text(json.dumps({"version": 1, "hooks": {"stop": [old]}}))
    assert not user_hooks.covers("stop")  # its launcher is gone, so the plugin's own hook runs
    user_hooks.install()
    [entry] = json.loads(file.read_text(encoding="utf-8"))["hooks"]["stop"]
    assert entry["command"] == user_hooks.command("stop")


@pytest.mark.parametrize("text", ['{"hooks": // mine\n{}}', "[]", '{"hooks": {"stop": {}}}'])
def test_a_hooks_file_we_cannot_read_is_left_alone(tmp_path, text):
    from tokenops_cursor import user_hooks

    file = tmp_path / ".cursor" / "hooks.json"
    file.parent.mkdir(parents=True)
    file.write_text(text)
    added, removed = user_hooks.install(), user_hooks.remove()
    assert "did not change" in added and "did not change" in removed
    assert file.read_text() == text


def test_a_launcher_path_with_a_space_is_quoted_and_found_again(monkeypatch):
    from tokenops_cursor import user_hooks

    monkeypatch.setattr(user_hooks, "PLUGIN", pathlib.Path("/tmp/it's a folder"))
    text = user_hooks.command("stop")
    assert text.endswith("hook stop user") and "'" in text
    if os.name == "nt":
        assert text.startswith("& '")
        assert user_hooks._launcher({"command": text}).endswith("it's a folder/bin/tokenops.cmd")


def test_the_classic_editor_runs_both_hooks_but_counts_once(tmp_path):
    from tokenops_cursor import user_hooks

    data = tmp_path / "d"
    env = {"TOKENOPS_DATA": str(data)}
    assert _hook("stop", env=env).returncode == 0  # not in the user's file yet: the plugin's runs
    assert len((data / "turns.jsonl").read_text().splitlines()) == 1
    user_hooks.install()
    _hook("stop", env=env)  # the plugin's own hook steps aside
    assert len((data / "turns.jsonl").read_text().splitlines()) == 1
    _hook("stop", "user", env=env)
    assert len((data / "turns.jsonl").read_text().splitlines()) == 2


@pytest.mark.skipif(os.name != "nt", reason="Cursor runs hooks in PowerShell on Windows only")
def test_powershell_runs_the_installed_command(tmp_path):
    """As Cursor's new app does it: the payload in a here-string, piped to the command."""
    from tokenops_cursor import user_hooks

    payload = json.dumps(_base(input_tokens=1000, output_tokens=10))
    script = f"@'\n{payload}\n'@ | {user_hooks.command('stop')}"
    r = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True,
        env={**os.environ, "TOKENOPS_DATA": str(tmp_path / "d")},
    )
    assert (r.returncode, r.stdout) == (0, b"")
    row = json.loads((tmp_path / "d" / "turns.jsonl").read_text(encoding="utf-8"))
    assert row["in"] == 1000


def test_changing_a_saver_adds_the_hooks_and_status_only_warns(tmp_path, capsys):
    import tokenops_cli

    file = tmp_path / ".cursor" / "hooks.json"
    tokenops_cli.main(["doctor"])
    assert "no usage" in capsys.readouterr().out and not file.exists()  # the doctor needs them too
    tokenops_cli.main(["saver", "off"])
    assert "hooks.json" not in capsys.readouterr().out and not file.exists()
    tokenops_cli.main(["saver", "on"])
    out = capsys.readouterr().out
    assert "Added TokenOps' hooks" in out and "Warning" not in out and file.is_file()
    tokenops_cli.main(["saver", "status"])
    assert "hooks.json" not in capsys.readouterr().out
    tokenops_cli.main(["hooks", "remove"])
    capsys.readouterr()
    tokenops_cli.main(["saver", "status"])
    assert "Warning: TokenOps' hooks are not in" in capsys.readouterr().out


def test_a_chat_without_hook_records_is_warned_about(tmp_path, monkeypatch):
    from tokenops_cursor import hooks, user_hooks

    user_hooks.install()
    assert user_hooks.silent_note() == ""  # no chat yet
    made = time.time() + 100
    meta = tmp_path / ".grok" / "agent-host-daemon" / "sessions" / "c1" / "meta.json"
    meta.parent.mkdir(parents=True)
    meta.write_text(
        json.dumps({"sessionId": "c1", "createdAtMs": made * 1000, "updatedAtMs": made * 1000})
    )
    assert user_hooks.silent_note(made + 10) == ""  # its first hooks may still be running
    assert "did not run the TokenOps hooks" in user_hooks.silent_note(made + 600)
    monkeypatch.setattr(time, "time", lambda: made + 1)
    hooks.before_submit_prompt(_base(prompt="hi"))
    assert user_hooks.silent_note(made + 600) == ""
