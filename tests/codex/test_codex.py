"""Codex plugin: rollout reading, pricing, the doctor and the saver hooks."""

from __future__ import annotations

import json
import pathlib
import subprocess
import sys
import time

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
PLUGIN = ROOT / "integrations" / "codex"
FIXTURE = pathlib.Path(__file__).with_name("fixtures") / "rollout-fix-a-test.jsonl"
FAKE_RTK = ROOT / "tests" / "claude_code" / "fake_rtk.py"


@pytest.fixture(autouse=True)
def plugin(tmp_path, monkeypatch):
    """Import the Codex plugin's copy of the core, fresh for each test."""
    for name in list(sys.modules):
        if name.startswith(("tokenops_core", "tokenops_codex", "tokenops_cli")):
            del sys.modules[name]
    monkeypatch.syspath_prepend(str(PLUGIN / "scripts"))
    monkeypatch.setenv("TOKENOPS_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex"))
    yield
    for name in list(sys.modules):
        if name.startswith(("tokenops_core", "tokenops_codex", "tokenops_cli")):
            del sys.modules[name]


def _rollout(tmp_path, lines: list[dict], name="rollout-2026-12-16T10-00-00-x.jsonl"):
    path = tmp_path / "codex" / "sessions" / "2026" / "12" / "16" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(x) + "\n" for x in lines), encoding="utf-8")
    return path


def _typed(ts, text):
    item = {"type": "UserMessage", "content": [{"type": "text", "text": text}]}
    return {
        "type": "event_msg",
        "timestamp": ts,
        "payload": {"type": "item_completed", "item": item},
    }


def _record(ts, rid, inp, cached, out=100):
    usage = {"input_tokens": inp, "cached_input_tokens": cached, "output_tokens": out}
    payload = {"response_id": rid, "model": "gpt-6-sol", "usage": usage}
    return {"type": "token_usage_record", "timestamp": ts, "payload": payload}


def test_real_rollout_is_read_and_priced():
    from tokenops_codex import rollout
    from tokenops_core.sessions import prompts

    events, cwd, (tool, rtk) = rollout.read(str(FIXTURE))
    found = prompts(events, str(FIXTURE), "fx", set())
    assert cwd == "/home/dev/fx" and len(found) == 1
    p = found[0]
    assert p.text.startswith("The test in test_calc.py fails")
    assert len(p.calls) == 6
    # 74,910 input of which 71,083 cached, 523 output, at gpt-6-luna $0.10 / $0.01 / $0.50 per 1M
    assert p.cost == pytest.approx(((74_910 - 71_083) * 0.1 + 71_083 * 0.01 + 523 * 0.5) / 1e6)
    assert tool > 0 and 0 < rtk < tool  # pytest runs count for RTK, PowerShell listings do not


def test_older_codex_without_records_uses_token_counts(tmp_path):
    from tokenops_codex import rollout

    def count(ts, total, last):
        info = {"total_token_usage": {"total_tokens": total}, "last_token_usage": last}
        return {
            "type": "event_msg",
            "timestamp": ts,
            "payload": {"type": "token_count", "info": info},
        }

    last = {"input_tokens": 1000, "cached_input_tokens": 800, "output_tokens": 10}
    path = _rollout(
        tmp_path,
        [
            {
                "type": "turn_context",
                "timestamp": "2026-12-16T10:00:00Z",
                "payload": {"model": "gpt-6-sol"},
            },
            _typed("2026-12-16T10:00:00Z", "hi"),
            count("2026-12-16T10:00:01Z", 1010, last),
            count("2026-12-16T10:00:02Z", 1010, last),  # repeated: same running total
        ],
    )
    events = rollout.read(str(path))[0]
    used = [e for e in events if type(e).__name__ == "Used"]
    assert len(used) == 1 and used[0].model == "gpt-6-sol"
    assert used[0].usage["input_tokens"] == 200 and used[0].usage["cache_read_input_tokens"] == 800


def test_doctor_finds_the_first_message_after_a_break(tmp_path):
    import tokenops_cli

    _rollout(
        tmp_path,
        [
            {
                "type": "session_meta",
                "timestamp": "2026-12-16T10:00:00Z",
                "payload": {"cwd": "/w/shop"},
            },
            _typed("2026-12-16T10:00:00Z", "add the cart page"),
            _record("2026-12-16T10:00:05Z", "r1", 120_000, 0),
            _record("2026-12-16T10:01:00Z", "r2", 121_000, 119_000),
            _typed("2026-12-16T12:00:00Z", "now the tests"),
            _record("2026-12-16T12:00:05Z", "r3", 122_000, 0),  # back after 2 h: all uncached
        ],
    )
    d = tokenops_cli.diagnose(36500, 3)
    assert (d.sessions, d.rebuys) == (1, 1)
    assert d.rebuy_usd == pytest.approx(122_000 * 2.0 / 1e6)
    back = next(p for p in d.prompts if p.text == "now the tests")
    assert back.cause == "CACHE EXPIRED"
    assert next(p for p in d.prompts if p.text != back.text).cause == "BIG NEW INPUT"  # cold start
    from tokenops_core.doctor import render

    text = render(d)
    assert "of your Codex usage went to the first message after a break" in text
    assert "/compact before leaving" in text and "/new + note" in text


def test_guard_holds_once_after_the_cache_expired(tmp_path):
    from tokenops_codex import hooks
    from tokenops_core import settings
    from tokenops_core.sessions import epoch

    settings.save_config({"saver": True})
    path = _rollout(tmp_path, [_record("2026-12-16T10:00:00Z", "r1", 200_000, 190_000)])
    payload = {"session_id": "s1", "transcript_path": str(path), "prompt": "go on"}
    later = epoch("2026-12-16T11:00:00Z")
    held = hooks.user_prompt_submit(payload, now=later)
    assert held["decision"] == "block" and "uncached, at the full input price" in held["reason"]
    assert "/new and paste" in held["reason"]
    assert hooks.user_prompt_submit(payload, now=later) is None  # sent again: goes through
    soon = epoch("2026-12-16T10:05:00Z")
    assert hooks.user_prompt_submit({**payload, "session_id": "s2"}, now=soon) is None


def test_guard_waits_two_hours_on_a_chatgpt_plan(tmp_path):
    from tokenops_codex import hooks, rollout
    from tokenops_core import settings
    from tokenops_core.sessions import epoch

    def limits(plan):
        payload = {"type": "token_count", "info": None, "rate_limits": {"plan_type": plan}}
        return {"type": "event_msg", "timestamp": "2026-12-16T10:00:01Z", "payload": payload}

    settings.save_config({"saver": True})
    record = _record("2026-12-16T10:00:00Z", "r1", 200_000, 190_000)
    # A failed call can log no plan after one that did (seen in Codex 0.178.0).
    plan = _rollout(tmp_path, [record, limits("plus"), limits(None)])
    key = _rollout(tmp_path, [record, limits(None)], name="rollout-2026-12-16T10-00-00-y.jsonl")
    assert rollout.on_plan(str(plan)) and not rollout.on_plan(str(key))

    def send(path, sid, at):
        payload = {"session_id": sid, "transcript_path": str(path), "prompt": "go on"}
        return hooks.user_prompt_submit(payload, now=epoch(at))

    assert send(plan, "s1", "2026-12-16T11:15:00Z") is None  # 75 min: likely still cached
    reason = send(plan, "s1", "2026-12-16T12:05:00Z")["reason"]
    assert "has probably expired (2.1 h" in reason
    assert reason.index("/new") < reason.index("/compact now reads the whole")
    assert send(plan, "s1", "2026-12-16T12:05:00Z") is None  # sent again: goes through
    assert "cache expired (31 min" in send(key, "s2", "2026-12-16T10:31:00Z")["reason"]


def test_rtk_rewrites_shell_commands_with_an_allow(monkeypatch):
    from tokenops_codex import hooks
    from tokenops_core import settings

    monkeypatch.setattr(hooks, "_windows", lambda: False)
    monkeypatch.setenv("TOKENOPS_RTK", f'"{sys.executable}" "{FAKE_RTK}"')
    settings.save_config({"saver": True})
    assert hooks.rtk_status().startswith("on")
    payload = {"session_id": "s1", "tool_name": "Bash", "tool_input": {"command": "git status"}}
    out = hooks.pre_tool_use(payload)["hookSpecificOutput"]
    assert (
        out["permissionDecision"] == "allow" and out["updatedInput"]["command"] == "rtk git status"
    )
    assert hooks.pre_tool_use({**payload, "tool_input": {"command": "cat a.py"}}) is None
    assert hooks.pre_tool_use({**payload, "tool_name": "apply_patch"}) is None


def test_rtk_is_skipped_on_windows_and_status_says_why(monkeypatch, capsys):
    """RTK fails as the separate user Codex's Windows sandbox runs commands as."""
    import tokenops_cli
    from tokenops_codex import hooks
    from tokenops_core import settings

    monkeypatch.setattr(hooks, "_windows", lambda: True)
    monkeypatch.setenv("TOKENOPS_RTK", f'"{sys.executable}" "{FAKE_RTK}"')
    settings.save_config({"saver": True})
    payload = {"session_id": "s1", "tool_name": "Bash", "tool_input": {"command": "git status"}}
    assert hooks.pre_tool_use(payload) is None
    tokenops_cli.main(["saver", "status"])
    lines = {w[0]: line for line in capsys.readouterr().out.splitlines() if (w := line.split())}
    assert lines["rtk"].split()[1] == "off" and "separate user" in lines["rtk"]
    assert lines["trim"].split()[1] == "on" and lines["loop_guard"].split()[1] == "on"


def test_hook_entry_point_fails_open():
    r = subprocess.run(
        [sys.executable, str(PLUGIN / "scripts" / "tokenops_hook.py"), "UserPromptSubmit"],
        input="not json",
        capture_output=True,
        text=True,
    )
    assert (r.returncode, r.stdout) == (0, "")


def test_manifest_and_marketplace_point_at_the_plugin():
    manifest = json.loads((PLUGIN / ".codex-plugin" / "plugin.json").read_text(encoding="utf-8"))
    market = json.loads((ROOT / ".agents" / "plugins" / "marketplace.json").read_text("utf-8"))
    assert manifest["name"] == market["plugins"][0]["name"] == "tokenops"
    assert (ROOT / market["plugins"][0]["source"]["path"] / ".codex-plugin").is_dir()
    hooks = json.loads((PLUGIN / "hooks" / "hooks.json").read_text(encoding="utf-8"))["hooks"]
    assert set(hooks) == {"SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse"}
    for skill in ("doctor", "saver", "prices"):
        assert (PLUGIN / "skills" / skill / "SKILL.md").exists()


def _session_meta(sid, ts, parent=None):
    payload = {"id": sid, "timestamp": ts, "cwd": "/w"}
    if parent:
        payload["parent_thread_id"] = parent
    return {"type": "session_meta", "timestamp": ts, "payload": payload}


def _saver_on(at: float):
    import os

    from tokenops_core import settings

    settings.save_config({"saver": True, "saver_on_at": at})
    os.utime(settings.config_path(), (at, at))


def _iso(t: float) -> str:
    import datetime

    return datetime.datetime.fromtimestamp(t, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


T0 = time.time() - 7200  # saver mode set two hours ago
LATER = _iso(T0 + 600)  # a session that began 10 minutes after that


def test_saver_warns_when_codex_skipped_the_hooks(tmp_path):
    """Card b9: Codex skips untrusted (or changed) plugin hooks yet logs them as run."""
    from tokenops_codex import hooks

    _saver_on(T0)
    _rollout(tmp_path, [_session_meta("s-new", LATER)])
    note = hooks.silent_note(now=T0 + 3600)
    assert "did not run the TokenOps hooks" in note
    assert "Settings > Hooks" in note and "/hooks" in note

    hooks.session_start({"session_id": "s-new", "transcript_path": ""})  # the hooks ran
    assert hooks.silent_note(now=T0 + 3600) == ""


def test_no_hook_warning_without_a_fair_chance(tmp_path):
    from tokenops_codex import hooks

    _saver_on(T0)
    assert hooks.silent_note(now=T0 + 3600) == ""  # no session at all
    _rollout(tmp_path, [_session_meta("s-old", _iso(T0 - 600))])
    assert hooks.silent_note(now=T0 + 3600) == ""  # began before saver mode was set
    assert hooks.silent_note(now=T0 + 600 + 30) == ""  # too young: SessionStart may be running
    _rollout(tmp_path, [_session_meta("s-sub", LATER, parent="s-old")], name="rollout-sub.jsonl")
    assert hooks.silent_note(now=T0 + 3600) == ""  # a subagent's rollout has no SessionStart


@pytest.mark.parametrize(
    "commands",
    [["set rtk off"], ["trim 4000"], ["on"], ["off", "on"]],
    ids=["set", "trim", "on again", "off and on"],
)
def test_a_settings_change_in_the_chat_does_not_hide_the_hook_warning(tmp_path, commands):
    import tokenops_cli
    from tokenops_codex import hooks

    _saver_on(T0)
    _rollout(tmp_path, [_session_meta("s-new", LATER)])
    for command in commands:  # saved now, after the session began
        tokenops_cli.main(["saver", *command.split()])
    assert "did not run the TokenOps hooks" in hooks.silent_note()


def test_settings_from_an_older_version_count_from_their_last_save(tmp_path):
    import os

    from tokenops_codex import hooks
    from tokenops_core import settings

    settings.data_dir()
    settings.config_path().write_text('{"saver": true}', encoding="utf-8")
    os.utime(settings.config_path(), (T0, T0))
    _rollout(tmp_path, [_session_meta("s-new", LATER)])
    assert "did not run the TokenOps hooks" in hooks.silent_note()
    settings.save_config({**settings.load_config(), "saver": False})
    settings.save_config({**settings.load_config(), "saver": True})
    assert abs(settings.load_config()["saver_on_at"] - T0) < 2  # kept, not the time of this save
    assert "did not run the TokenOps hooks" in hooks.silent_note()


def test_no_hook_warning_for_a_session_whose_hooks_ran_while_saver_mode_was_off(tmp_path):
    import tokenops_cli
    from tokenops_codex import hooks

    _saver_on(T0)
    tokenops_cli.main(["saver", "off"])
    _rollout(tmp_path, [_session_meta("s-new", LATER)])
    hooks.session_start({"session_id": "s-new", "transcript_path": ""})
    tokenops_cli.main(["saver", "on"])
    assert hooks.silent_note() == ""


def test_sessions_leave_nothing_behind_if_saver_mode_was_never_on():
    from tokenops_codex import hooks
    from tokenops_core import settings

    hooks.session_start({"session_id": "s1", "transcript_path": ""})
    assert settings.load_session("s1") == {}


def test_turning_saver_mode_on_does_not_warn_about_an_earlier_session(tmp_path):
    import tokenops_cli
    from tokenops_codex import hooks

    _rollout(tmp_path, [_session_meta("s-old", LATER)])
    tokenops_cli.main(["saver", "on"])
    assert hooks.silent_note() == ""


def test_saver_status_and_doctor_show_the_hook_warning(tmp_path, capsys):
    import tokenops_cli

    _saver_on(T0)
    _rollout(tmp_path, [_session_meta("s-new", LATER), _typed(LATER, "hi")])
    tokenops_cli.main(["saver", "status"])
    out = capsys.readouterr().out
    assert out.index("Saver mode is on.") < out.index("did not run the TokenOps hooks")
    tokenops_cli.main(["doctor", "--days", "36500"])
    assert "did not run the TokenOps hooks" in capsys.readouterr().out
    tokenops_cli.main(["saver", "off"])
    assert "did not run" not in capsys.readouterr().out


SKILLS = ("doctor", "prices", "saver", "saver-eval", "send-diagnostics")


@pytest.mark.parametrize("skill", SKILLS)
def test_skills_call_the_cli_by_its_full_path(skill):
    """Outside the sandbox Codex runs from another folder, so a bare ``..\\..\\bin`` is not found."""
    text = (PLUGIN / "skills" / skill / "SKILL.md").read_text(encoding="utf-8")
    assert "`SKILL_DIR/../../bin/tokenops.cmd " in text
    assert '`python3 "SKILL_DIR/../../scripts/tokenops_cli.py" ' in text
    assert "..\\..\\bin" not in text and "`python3 ../../" not in text


@pytest.mark.parametrize("skill", ("prices", "saver", "send-diagnostics"))
def test_skills_that_save_settings_leave_the_sandbox_on_the_first_try(skill):
    text = (PLUGIN / "skills" / skill / "SKILL.md").read_text(encoding="utf-8")
    assert "escalated permissions (outside the sandbox) on the first try" in text


def test_saver_on_says_one_line_when_settings_cannot_be_written(tmp_path, monkeypatch, capsys):
    """Codex's sandbox refuses writes to ~/.tokenops: no traceback, a hint to leave the sandbox."""
    import os

    import tokenops_cli
    from tokenops_core import settings

    def refuse(self, *a, **k):
        raise PermissionError(13, "Permission denied", str(self))

    settings.data_dir()
    monkeypatch.setattr(pathlib.Path, "write_text", refuse)
    with pytest.raises(SystemExit) as e:
        tokenops_cli.main(["saver", "on"])
    out = capsys.readouterr()
    assert e.value.code == 1 and out.out == ""
    assert out.err.count("\n") == 1
    assert "could not write" in out.err and "config.tmp" in out.err
    assert "Permission denied" in out.err and "outside the sandbox" in out.err
    assert not os.path.exists(settings.config_path())


#: The id Codex 0.179 gave a command run by a script, and one for a command the model ran directly.
IN_SCRIPT = "exec-233ca6ab-fd8a-4f68-b4c7-3a7298ce744f"
DIRECT = "call_86eace44c1a14fc9a471da6bba8d49ca"


def _ran(tool_use_id, output, command="git log --stat"):
    from tokenops_codex import hooks

    return hooks.post_tool_use(
        {
            "session_id": "s1",
            "tool_name": "Bash",
            "tool_use_id": tool_use_id,
            "tool_input": {"command": command},
            "tool_response": output,
        }
    )


def test_a_large_output_in_a_script_is_left_whole_with_a_note():
    """Card b17: replacing it throws in the script, and its later commands never run."""
    from tokenops_core import governor, settings

    settings.save_config({"saver": True})
    answer = _ran(IN_SCRIPT, "a line of output\n" * 4000)
    assert set(answer) == {"hookSpecificOutput"}  # no decision, no continue
    assert "very large" in answer["hookSpecificOutput"]["additionalContext"]
    assert governor.saved()["tokens"] == 0
    assert not any(row.get("removed") or row.get("cut") for row in governor.recent(1))


@pytest.mark.parametrize("tool_use_id", [DIRECT, None], ids=["direct", "no id"])
def test_a_large_output_outside_a_script_is_still_trimmed(tool_use_id):
    from tokenops_core import governor, settings

    settings.save_config({"saver": True})
    answer = _ran(tool_use_id, "a line of output\n" * 4000)
    assert answer["decision"] == "block" and "TokenOps trimmed this output" in answer["reason"]
    assert governor.saved()["tokens"] > 0


def test_the_loop_guard_asks_codex_to_stop_in_a_script_and_stops_it_elsewhere():
    from tokenops_core import settings

    policies = {"progress_guard": {"repeats": 2, "max_corrections": 0}}
    settings.save_config({"saver": True, "policies": policies})
    _ran(IN_SCRIPT, "same", "echo same")
    answer = _ran(IN_SCRIPT, "same", "echo same")
    assert set(answer) == {"hookSpecificOutput"}
    assert "Stop and ask the user" in answer["hookSpecificOutput"]["additionalContext"]

    _ran(DIRECT, "same", "echo same")
    answer = _ran(DIRECT, "same", "echo same")
    assert answer["continue"] is False and "TokenOps stopped this turn" in answer["stopReason"]


def test_code_read_in_a_script_is_not_pruned():
    from tokenops_core import settings

    settings.save_config({"saver": True, "savers": {"prune": "on"}})
    code = "".join(
        f'def f{n}(a, b):\n    """Add two numbers, number {n}."""\n    # a comment\n'
        "    total = a + b\n    return total\n\n\n"
        for n in range(20)
    )
    assert _ran(DIRECT, code, "cat a.py")["decision"] == "block"
    assert "decision" not in (_ran(IN_SCRIPT, code, "cat b.py") or {})
