"""Pi extension: session file reading and the doctor. The rows have Pi's own session format."""

from __future__ import annotations

import json
import pathlib
import subprocess
import sys
from datetime import datetime, timezone

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
EXT = ROOT / "integrations" / "pi"
MODS = ("tokenops_core", "tokenops_engine", "tokenops_pi", "tokenops_cli", "tokenops_hook")


def _purge() -> None:
    for name in list(sys.modules):
        if name.startswith(MODS):
            del sys.modules[name]


@pytest.fixture(autouse=True)
def plugin(tmp_path, monkeypatch):
    _purge()
    monkeypatch.syspath_prepend(str(EXT / "scripts"))
    monkeypatch.setenv("TOKENOPS_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("PI_CODING_AGENT_DIR", str(tmp_path / "agent"))
    monkeypatch.delenv("PI_CODING_AGENT_SESSION_DIR", raising=False)
    yield
    _purge()


def _entry(ts: str, **message) -> dict:
    return {"type": "message", "id": ts[-6:-1], "timestamp": ts, "message": message}


def _reply(ts: str, inp: int, read: int, write: int, out: int, *blocks) -> dict:
    usage = {"input": inp, "output": out, "cacheRead": read, "cacheWrite": write}
    content = [*blocks, {"type": "text", "text": "ok"}]
    model = "anthropic/claude-sonnet-4.5"
    return _entry(ts, role="assistant", model=model, usage=usage, content=content)


CALL = {"type": "toolCall", "id": "t1", "name": "bash", "arguments": {"command": "git status"}}
ROWS = [
    {"type": "session", "id": "s", "timestamp": "2026-12-16T10:00:00Z", "cwd": "/home/me/shop"},
    _entry("2026-12-16T10:00:01Z", role="user", content=[{"type": "text", "text": "add a cart"}]),
    _reply("2026-12-16T10:00:02Z", 10, 0, 30_000, 100, CALL),
    _entry(
        "2026-12-16T10:00:03Z",
        role="toolResult",
        toolCallId="t1",
        content=[{"type": "text", "text": "x" * 500}],
    ),
    _reply("2026-12-16T10:00:04Z", 10, 30_000, 200, 100),
    _entry("2026-12-16T14:00:00Z", role="user", content="now the tests"),
    _reply("2026-12-16T14:00:05Z", 10, 0, 31_000, 100),  # back after 4 h: written again
]


def _session(tmp_path, rows, name="2026-12-16T10-00-00_s.jsonl") -> str:
    path = tmp_path / "agent" / "sessions" / "--home-me-shop--" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return str(path)


def test_session_is_read_and_priced(tmp_path):
    from tokenops_pi import session_files

    events, (tool, rtk), cwd = session_files.read(_session(tmp_path, ROWS))
    assert cwd == "/home/me/shop" and tool == rtk == 500
    used = [e for e in events if hasattr(e, "usage")]
    assert used[0].model == "claude-sonnet-4-5"
    assert used[1].usage["cache_read_input_tokens"] == 30_000


def test_a_forked_session_does_not_count_twice(tmp_path):
    from tokenops_pi import session_files

    _session(tmp_path, ROWS)
    _, once, _, _ = session_files.find(36500)
    _session(tmp_path, ROWS, "2026-12-16T15-00-00_fork.jsonl")
    _, twice, _, _ = session_files.find(36500)
    assert sum(p.cost for p in twice) == pytest.approx(sum(p.cost for p in once)) and once


def test_the_doctor_finds_the_break(tmp_path, capsys):
    import tokenops_cli

    _session(tmp_path, ROWS)
    tokenops_cli.main(["doctor", "36500"])
    text = capsys.readouterr().out
    assert "CACHE EXPIRED" in text and "now the tests" in text
    assert "1 time the cache" in text
    assert "saved ~-" not in text and "/compact before" not in text  # it would cost more here


def _saver(tmp_path, **config) -> None:
    (tmp_path / "data").mkdir(exist_ok=True)
    text = json.dumps({"saver": True, "savers": {"rtk": "on"}, **config})
    (tmp_path / "data" / "config.json").write_text(text, encoding="utf-8")


def test_saver_command_turns_it_on(capsys):
    import tokenops_cli

    tokenops_cli.main(["saver", "on"])
    tokenops_cli.main(["saver", "status"])
    text = capsys.readouterr().out
    assert "Saver mode is on" in text and "resume_guard" in text and "config.json" in text


def test_the_guard_holds_the_first_message_after_a_break_once(tmp_path):
    from tokenops_pi import hooks

    _saver(tmp_path)
    rows = [*ROWS, _reply("2026-12-16T14:01:00Z", 10, 31_000, 120_000, 100)]
    call = {"session_id": "s", "session_file": _session(tmp_path, rows), "prompt": "go on"}
    later = datetime(2026, 12, 16, 20, tzinfo=timezone.utc).timestamp()
    held = hooks.prompt(call, now=later)
    assert held and "/compact" in held["block"]
    assert hooks.prompt(call, now=later + 5) is None


def test_a_long_result_is_trimmed_and_a_command_rewritten(tmp_path, monkeypatch):
    from tokenops_core import rtk
    from tokenops_pi import hooks

    _saver(tmp_path)
    monkeypatch.setattr(rtk, "rtk_command", lambda: "rtk")
    monkeypatch.setattr(rtk, "rewrite", lambda command, *a, **k: f"rtk {command}")
    call = {"session_id": "s", "session_file": "", "tool_name": "bash"}
    call["tool_input"] = {"command": "git status"}
    assert hooks.before_tool(call) == {"command": "rtk git status"}
    assert hooks.before_tool({**call, "tool_name": "read"}) is None
    answer = hooks.after_tool({**call, "tool_output": "one row of a build log\n" * 5000})
    assert len(answer["output"]) < 12_000


def test_rtk_set_up_in_pi_itself_is_left_alone(tmp_path, monkeypatch):
    from tokenops_core import rtk
    from tokenops_pi import hooks

    monkeypatch.setattr(rtk, "rtk_command", lambda: "rtk")
    assert hooks.rtk_status().startswith("on")
    (tmp_path / "agent" / "extensions" / "pi-rtk").mkdir(parents=True)
    assert hooks.active_savers() == ["rtk"] and "set up in Pi itself" in hooks.rtk_status()


def test_hook_entry_point_fails_open():
    hook = str(EXT / "scripts" / "tokenops_hook.py")
    r = subprocess.run([sys.executable, hook, "Prompt"], input="x", capture_output=True, text=True)
    assert (r.returncode, r.stdout) == (0, "")


def test_package_points_pi_at_the_extension():
    package = json.loads((EXT / "package.json").read_text(encoding="utf-8"))
    assert package["pi"] == {"extensions": ["./index.js"]}
    source = (EXT / "index.js").read_text(encoding="utf-8")
    assert "tokenops-${name}" in source and "appendEntry" in source
    for event in ("session_start", "input", "tool_call", "tool_result"):
        assert f'pi.on("{event}"' in source
