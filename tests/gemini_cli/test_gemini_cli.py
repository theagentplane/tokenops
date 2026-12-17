"""Gemini CLI extension: chat log reading, pricing, the doctor and the saver hooks."""

from __future__ import annotations

import json
import pathlib
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
EXT = ROOT / "integrations" / "gemini-cli"
FIXTURE = pathlib.Path(__file__).with_name("fixtures") / "session-fix-a-test.jsonl"
FAKE_RTK = ROOT / "tests" / "claude_code" / "fake_rtk.py"
MODS = ("tokenops_core", "tokenops_gemini", "tokenops_cli")


@pytest.fixture(autouse=True)
def plugin(tmp_path, monkeypatch):
    """Import the extension's copy of the core, fresh for each test."""
    for name in list(sys.modules):
        if name.startswith(MODS):
            del sys.modules[name]
    monkeypatch.syspath_prepend(str(EXT / "scripts"))
    monkeypatch.setenv("TOKENOPS_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("GEMINI_CLI_HOME", str(tmp_path))
    yield
    for name in list(sys.modules):
        if name.startswith(MODS):
            del sys.modules[name]


def _session(tmp_path, rows: list[dict], name="session-2026-12-16T10-00-x.jsonl"):
    path = tmp_path / ".gemini" / "tmp" / "shop" / "chats" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    meta = {"sessionId": "x", "kind": "main"}
    path.write_text("".join(json.dumps(x) + "\n" for x in [meta, *rows]), encoding="utf-8")
    return path


def _typed(ts, text):
    return {"id": ts, "timestamp": ts, "type": "user", "content": [{"text": text}]}


def _reply(ts, rid, inp, cached, out=100, calls=None):
    tokens = {"input": inp, "output": out, "cached": cached, "thoughts": 0}
    row = {"id": rid, "timestamp": ts, "type": "gemini", "tokens": tokens}
    return {**row, "model": "gemini-3.8-flash", **({"toolCalls": calls} if calls else {})}


def test_real_session_is_read_and_priced():
    from tokenops_core.sessions import prompts
    from tokenops_gemini import chats

    events, (tool, rtk) = chats.read(str(FIXTURE))
    found = prompts(events, str(FIXTURE), "fx", set())
    assert len(found) == 1  # the CLI's own <session_context> is not a typed prompt
    p = found[0]
    assert p.text.startswith("Read test_calc.py and calc.py")
    assert len(p.calls) == 4  # one response written up to three times counts once
    # 41,679 input of which 26,457 cached, 1,560 output with thoughts, at $0.75 / $0.075 / $3.75
    assert p.cost == pytest.approx(((41_679 - 26_457) * 0.75 + 26_457 * 0.075 + 1_560 * 3.75) / 1e6)
    assert tool > 0 and rtk == 0  # no shell commands in this session


def test_shell_output_counts_for_rtk(tmp_path):
    from tokenops_gemini import chats

    call = [{"id": "c1", "name": "run_shell_command", "args": {"command": "pytest -q"}}]
    result = {"functionResponse": {"id": "c1", "name": "run_shell_command", "response": {}}}
    result["functionResponse"]["response"] = {"output": "x" * 500}
    path = _session(
        tmp_path,
        [
            _typed("2026-12-16T10:00:00Z", "run the tests"),
            _reply("2026-12-16T10:00:05Z", "r1", 5000, 0, calls=call),
            {"id": "u2", "timestamp": "2026-12-16T10:00:06Z", "type": "user", "content": [result]},
        ],
    )
    _, (tool, rtk) = chats.read(str(path))
    assert tool == rtk > 500


def test_doctor_finds_the_first_message_after_a_break(tmp_path):
    import tokenops_cli

    _session(
        tmp_path,
        [
            _typed("2026-12-16T10:00:00Z", "add the cart page"),
            _reply("2026-12-16T10:00:05Z", "r1", 120_000, 0),
            _reply("2026-12-16T10:01:00Z", "r2", 121_000, 119_000),
            _typed("2026-12-16T12:00:00Z", "now the tests"),
            _reply("2026-12-16T12:00:05Z", "r3", 122_000, 0),  # back after 2 h: all uncached
        ],
    )
    d = tokenops_cli.diagnose(36500, 3)
    assert (d.sessions, d.rebuys) == (1, 1)
    assert d.rebuy_usd == pytest.approx(122_000 * 0.75 / 1e6)
    back = next(p for p in d.prompts if p.text == "now the tests")
    assert back.cause == "CACHE EXPIRED"
    from tokenops_core.doctor import render

    text = render(d)
    assert "of your Gemini usage went to the first message after a break" in text
    assert "/compress before leaving" in text


def test_guard_denies_once_after_the_cache_expired(tmp_path):
    from tokenops_core import settings
    from tokenops_core.sessions import epoch
    from tokenops_gemini import hooks

    settings.save_config({"saver": True})
    path = _session(tmp_path, [_reply("2026-12-16T10:00:00Z", "r1", 200_000, 190_000)])
    payload = {"session_id": "s1", "transcript_path": str(path), "prompt": "go on"}
    later = epoch("2026-12-16T11:00:00Z")
    held = hooks.before_agent(payload, now=later)
    assert held["decision"] == "deny" and "uncached, at the full input price" in held["reason"]
    assert hooks.before_agent(payload, now=later) is None  # sent again: goes through
    soon = epoch("2026-12-16T10:03:00Z")
    assert hooks.before_agent({**payload, "session_id": "s2"}, now=soon) is None


def test_rtk_rewrites_shell_commands(monkeypatch):
    from tokenops_core import settings
    from tokenops_gemini import hooks

    monkeypatch.setenv("TOKENOPS_RTK", f'"{sys.executable}" "{FAKE_RTK}"')
    settings.save_config({"saver": True})
    payload = {
        "session_id": "s1",
        "tool_name": "run_shell_command",
        "tool_input": {"command": "git status"},
    }
    out = hooks.before_tool(payload)["hookSpecificOutput"]
    assert out["tool_input"] == {"command": "rtk git status"}
    assert hooks.before_tool({**payload, "tool_input": {"command": "cat a.py"}}) is None
    assert hooks.before_tool({**payload, "tool_name": "read_file"}) is None


def test_hook_entry_point_fails_open():
    r = subprocess.run(
        [sys.executable, str(EXT / "scripts" / "tokenops_hook.py"), "BeforeAgent"],
        input="not json",
        capture_output=True,
        text=True,
    )
    assert (r.returncode, r.stdout) == (0, "")


def test_manifest_commands_and_hooks():
    manifest = json.loads((EXT / "gemini-extension.json").read_text(encoding="utf-8"))
    assert manifest["name"] == "tokenops"
    hooks = json.loads((EXT / "hooks" / "hooks.json").read_text(encoding="utf-8"))["hooks"]
    assert set(hooks) == {"SessionStart", "BeforeAgent", "BeforeTool", "AfterTool"}
    for name in ("doctor", "saver", "prices"):
        toml = (EXT / "commands" / "tokenops" / f"{name}.toml").read_text(encoding="utf-8")
        assert toml.split('"""')[1].strip().startswith(f"TokenOps command: {name} {{{{args}}}}")


def test_commands_are_answered_in_the_hook_without_a_model_call(tmp_path):
    from tokenops_gemini import hooks

    _session(
        tmp_path,
        [_typed("2026-12-16T10:00:00Z", "hi"), _reply("2026-12-16T10:00:05Z", "r1", 9000, 0)],
    )
    out = hooks.before_agent(
        {"session_id": "s", "prompt": "TokenOps command: doctor 36500\n\nnote"}
    )
    assert out["decision"] == "deny" and "Why am I hitting my limit?" in out["reason"]
    assert "last 36500 days" in out["reason"]
    status = hooks.before_agent({"session_id": "s", "prompt": "TokenOps command: saver status"})
    assert status["reason"].startswith("Saver mode is off")
    assert hooks.before_agent({"session_id": "s", "prompt": "fix the bug"}) is None
