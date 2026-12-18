"""Claude Code plugin: caveman, and the evaluation of savers set to ``ab``."""

from __future__ import annotations

import json
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "integrations" / "claude-code" / "scripts"))

from tokenops_cc import ab, caveman, rtk, settings  # noqa: E402

FAKE = pathlib.Path(__file__).with_name("fake_rtk.py")


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    claude = tmp_path / "claude"
    skill = claude / "plugins" / "cache" / "caveman" / "caveman" / "4.2.0" / "skills" / "caveman"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: caveman\n---\n\nRespond terse like smart caveman.")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(claude))
    monkeypatch.setenv("TOKENOPS_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("CAVEMAN_DEFAULT_MODE", "off")
    monkeypatch.setenv("TOKENOPS_RTK", f'"{sys.executable}" "{FAKE}"')
    settings.save_config({"saver": True})
    return tmp_path


def _set(**savers) -> None:
    settings.save_config({"saver": True, "savers": savers})


def test_caveman_needs_its_own_default_off(monkeypatch):
    assert caveman.status().startswith("on")
    assert caveman.rules() == "Respond terse like smart caveman."
    monkeypatch.delenv("CAVEMAN_DEFAULT_MODE")
    monkeypatch.setenv("XDG_CONFIG_HOME", "/nonexistent")
    assert caveman.status().startswith("off (set caveman's default to off")


def test_a_session_draws_its_half_once_and_only_for_savers_set_to_ab(monkeypatch):
    from tokenops_core import modes

    bash = {"tool_name": "Bash", "tool_input": {"command": "git status"}}
    _set(caveman="ab", rtk="ab")
    monkeypatch.setattr(modes.random, "random", lambda: 0.1)  # both on
    out = ab.session_start({"session_id": "s1", "transcript_path": "t.jsonl"})
    assert "smart caveman" in out["hookSpecificOutput"]["additionalContext"]
    assert settings.load_session("s1")["arms"] == {"rtk": True, "caveman": True}
    monkeypatch.setattr(modes.random, "random", lambda: 0.9)  # a resume keeps the first draw
    assert ab.session_start({"session_id": "s1", "source": "resume"}) is not None
    assert ab.session_start({"session_id": "s2"}) is None  # both off
    assert rtk.pre_tool_use({**bash, "session_id": "s2"}) is None
    _set(rtk="on")  # no draw, and the setting wins over an old one
    assert rtk.pre_tool_use({**bash, "session_id": "s2"}) is not None
    assert ab.session_start({"session_id": "s3"}) is None  # caveman is off unless asked for
    assert settings.load_session("s3")["arms"] == {}


def test_command_and_hooks_use_the_same_settings(tmp_path, monkeypatch):
    """Claude Code gives CLAUDE_PLUGIN_DATA to the hooks only, so it must not move the settings."""
    from tokenops_core.settings import data_key

    monkeypatch.delenv("TOKENOPS_DATA")
    command = data_key()
    monkeypatch.setenv("CLAUDE_PLUGIN_DATA", str(tmp_path / "plugin-data"))
    assert data_key() == command
    hooks = ROOT / "integrations" / "claude-code" / "hooks" / "hooks.json"
    assert "CLAUDE_PLUGIN_DATA" not in hooks.read_text(encoding="utf-8")


def _session(env, sid, arms, cost_per_prompt):
    path = env / f"{sid}.jsonl"
    usage = {"input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0}
    usage["input_tokens"] = round(cost_per_prompt * 2 / 4.0 * 1e6)  # 2 prompts, $4 per M input
    stamp = "2026-12-18T10:00:00Z"
    reply = {"id": sid, "model": "claude-opus-5-5", "usage": usage}
    lines = [
        {"type": "user", "timestamp": stamp, "message": {"role": "user", "content": "fix it"}},
        {"type": "user", "timestamp": stamp, "message": {"role": "user", "content": "test it"}},
        {"type": "user", "message": {"content": [{"type": "tool_result", "content": "ok"}]}},
        {"type": "assistant", "timestamp": stamp, "message": reply},
    ]
    path.write_text("".join(json.dumps(x) + "\n" for x in lines), encoding="utf-8")
    settings.save_session(sid, {"arms": arms, "transcript_path": str(path)})


def test_the_evaluation_says_which_savers_save_and_which_cost(env, capsys):
    import tokenops_cli
    from tokenops_core import evaluate

    _set(rtk="ab", caveman="ab", trim="ab")
    for i in range(10):
        _session(
            env, f"on{i}", {"rtk": True, "trim": False, "loop_guard": i % 2 == 0}, 0.8 + i / 100
        )
        _session(
            env, f"off{i}", {"rtk": False, "trim": True, "loop_guard": i % 2 == 1}, 1 + i / 100
        )
    rows = evaluate.compare(ab.session_usage)
    assert rows["rtk"].verdict == "saves" and rows["rtk"].change == pytest.approx(-0.19, abs=0.01)
    assert rows["rtk"].usd == pytest.approx(0.20 * 20, abs=0.01) and rows["rtk"].tokens > 0
    assert rows["trim"].verdict == "costs" and rows["trim"].usd < 0
    assert rows["loop_guard"].verdict == "unclear"
    before = settings.load_config()
    tokenops_cli.main(["saver-eval"])
    text = capsys.readouterr().out
    assert "Cost you extra: trim." in text and "/tokenops:saver set trim off" in text
    assert "tokens added" in text and "includes zero" in text
    assert settings.load_config() == before  # it only advises
    tokenops_cli.main(["saver", "set", "trim", "off"])
    assert settings.load_config()["savers"]["trim"] == "off"
    tokenops_cli.main(["saver-eval"])
    assert "nothing to turn off" in capsys.readouterr().out


def test_a_small_sample_is_never_advice(env):
    from tokenops_core import evaluate

    _set(rtk="ab")
    for i in range(3):
        _session(env, f"on{i}", {"rtk": True}, 2.0)
        _session(env, f"off{i}", {"rtk": False}, 1.0)
    assert evaluate.compare(ab.session_usage)["rtk"].verdict == "early"
    text = evaluate.report(ab.session_usage)
    assert "Small sample" in text and "Cost you extra" not in text
