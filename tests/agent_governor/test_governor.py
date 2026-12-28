"""The governor: savers and the SDK's policies behind each agent's hooks (ADR 0017)."""

from __future__ import annotations

import datetime as dt
import pathlib
import sys
import time

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "integrations" / "gemini-cli" / "scripts"  # any plugin: the copies are equal
PREFIXES = ("tokenops_core", "tokenops_engine", "tokenops_gemini", "tokenops_cli")


def _purge() -> None:
    for name in list(sys.modules):
        if name.startswith(PREFIXES):
            del sys.modules[name]


@pytest.fixture(autouse=True)
def gov(tmp_path, monkeypatch):
    _purge()
    monkeypatch.syspath_prepend(str(SCRIPTS))
    monkeypatch.setenv("TOKENOPS_DATA", str(tmp_path / "data"))
    from tokenops_core import governor, settings

    settings.save_config({"saver": True})
    yield governor
    _purge()


ALL = frozenset({"block", "context", "command", "output", "stop"})
BLOCK_ONLY = frozenset({"block", "command"})


def _after(governor, sid="s1", tool="read_file", output="x", **args):
    return governor.Event(
        governor.AFTER_TOOL, sid, tool=tool, tool_input=args or {"path": "a.py"}, tool_output=output
    )


def _call(governor, usd, ts):
    from tokenops_core.calls import Call

    return Call(ts=ts, cost=usd, model="claude-sonnet-4-5", usage={"output_tokens": 10}, gap=None)


def test_nothing_happens_with_saver_mode_off(gov):
    from tokenops_core import settings

    settings.save_config({"saver": False})
    d = gov.handle(_after(gov, output="y" * 200_000), ALL)
    assert d.output is None and not d.acted


def test_huge_output_is_trimmed_where_the_agent_can_replace_it(gov):
    text = "line\n" * 40_000
    d = gov.handle(_after(gov, output=text), ALL)
    assert d.output is not None and len(d.output) < len(text) // 10
    assert "TokenOps trimmed this output" in d.output
    assert d.output.startswith("line") and "tool_output_cap" in d.acted


def test_huge_output_becomes_a_note_where_the_agent_can_only_add_context(gov):
    d = gov.handle(_after(gov, output="z" * 100_000), frozenset({"block", "context"}))
    assert d.output is None and "very large" in d.context


def test_tool_policies_stay_quiet_where_the_agent_can_do_nothing_after_a_tool(gov):
    d = gov.handle(_after(gov, output="z" * 100_000), BLOCK_ONLY)
    assert d.output is None and not d.context and not d.acted


def test_small_outputs_pass_untouched(gov):
    d = gov.handle(_after(gov, output="ok"), ALL)
    assert d.output is None and not d.context and not d.block


def test_a_repeated_call_with_the_same_result_is_steered_then_stopped(gov):
    seen = []
    for _ in range(8):
        d = gov.handle(_after(gov, tool="run_shell", output="same error", cmd="make"), ALL)
        seen.append("stop" if d.block else "steer" if d.context else "-")
        if d.block:
            break
    assert "steer" in seen and seen[-1] == "stop"
    assert seen.index("steer") < seen.index("stop")


def test_a_repeated_call_with_a_new_result_is_progress(gov):
    for i in range(8):
        d = gov.handle(_after(gov, tool="run_shell", output=f"step {i}", cmd="make"), ALL)
        assert not d.context and not d.block


def test_a_policy_can_be_turned_off_and_prune_turned_on(gov):
    from tokenops_core import settings

    settings.save_config(
        {"saver": True, "policies": {"tool_output_cap": None, "tool_output_prune": {}}}
    )
    assert "tool_output_cap" not in gov.policies() and "tool_output_prune" in gov.policies()
    code = "".join(
        f'def f{i}():\n    """Doc {i} explains f{i} at length."""\n    return {i}\n'
        for i in range(60)
    )
    d = gov.handle(_after(gov, output=code), ALL)
    assert d.output is not None and "Doc 1 explains" not in d.output and "return 7" in d.output


def test_spend_cap_holds_the_prompt_once(gov):
    from tokenops_core import settings

    settings.save_config({"saver": True, "cap": {"usd": 1.0, "per": "session"}})
    now = time.time()
    under = [_call(gov, 0.30, now - 60), _call(gov, 0.30, now - 30)]
    over = [*under, _call(gov, 0.50, now - 10)]
    prompt = lambda calls: gov.Event(gov.PROMPT, "s1", prompt="go", calls=lambda: calls)  # noqa: E731
    assert not gov.handle(prompt(under), ALL).block
    held = gov.handle(prompt(over), ALL)
    assert "your cap is $1.00" in held.block and "$1.10" in held.block
    assert not gov.handle(prompt(over), ALL).block  # sending again goes through
    more = [*over, _call(gov, 0.30, now)]  # another quarter of the cap: warn again
    assert gov.handle(prompt(more), ALL).block


def test_daily_cap_counts_other_sessions_today(gov):
    from tokenops_core import settings

    settings.save_config({"saver": True, "cap": {"usd": 1.0, "per": "day"}})
    now = time.time()
    first = gov.Event(gov.PROMPT, "a", calls=lambda: [_call(gov, 0.70, now)])
    assert not gov.handle(first, ALL).block
    second = gov.Event(gov.PROMPT, "b", calls=lambda: [_call(gov, 0.40, now)])
    assert "today" in gov.handle(second, ALL).block


def test_daily_cap_leaves_out_what_a_session_spent_before_midnight(gov):
    from tokenops_core import settings

    settings.save_config({"saver": True, "cap": {"usd": 5.0, "per": "day"}})
    now = time.time()
    midnight = dt.datetime.combine(dt.date.fromtimestamp(now), dt.time.min).timestamp()
    calls = [_call(gov, 18.0, midnight - 1), _call(gov, 0.10, midnight)]
    prompt = lambda sid: gov.Event(gov.PROMPT, sid, prompt="go", calls=lambda: calls)  # noqa: E731
    assert not gov.handle(prompt("a"), ALL).block
    # Nor does yesterday's spend reach the total through another session's prompt.
    other = gov.Event(gov.PROMPT, "b", prompt="go", calls=lambda: [_call(gov, 0.10, now)])
    assert not gov.handle(other, ALL).block

    calls.append(_call(gov, 5.0, now))  # today's own spend still reaches the cap
    held = gov.handle(prompt("a"), ALL).block
    assert "$5.20 today" in held and "your cap is $5.00" in held


def test_session_cap_still_counts_the_whole_session_past_midnight(gov):
    from tokenops_core import settings

    settings.save_config({"saver": True, "cap": {"usd": 5.0, "per": "session"}})
    calls = [_call(gov, 18.0, time.time() - 86400), _call(gov, 0.10, time.time())]
    d = gov.handle(gov.Event(gov.PROMPT, "s1", prompt="go", calls=lambda: calls), ALL)
    assert "$18.10 in this session" in d.block


def test_a_broken_reader_never_breaks_the_agent(gov):
    from tokenops_core import settings

    settings.save_config({"saver": True, "cap": {"usd": 1.0}})

    def boom():
        raise ValueError("bad transcript")

    assert gov.handle(gov.Event(gov.PROMPT, "s1", calls=boom), ALL).block == ""


def test_status_lists_policies_cap_and_what_acted(gov):
    gov.handle(_after(gov, output="q" * 100_000), ALL)
    lines = "\n".join(gov.status_lines())
    assert "Spend cap" not in lines and "trim 1x" in lines


def test_the_engine_is_the_sdk_framework():
    """The plugins run the SDK's own policies: the copy is generated, not a fork."""
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "sync", ROOT / "scripts" / "sync-agent-plugins.py"
    )
    sync = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sync)
    assert sync.stale() == []
    files = sync.engine_files()
    assert "policies/progress_guard.py" in files and "boundary.py" not in files
    for data in files.values():
        assert b"tokenops.framework" not in data and b"from chronicle" not in data


# ---- each agent's adapter ------------------------------------------------- #

ADAPTERS = {
    "gemini-cli": "tokenops_gemini.hooks",
    "claude-code": "tokenops_cc.rtk",
    "codex": "tokenops_codex.hooks",
    "antigravity": "tokenops_agy.hooks",
}


def _adapter(monkeypatch, plugin: str):
    import importlib

    _purge()
    for name in list(sys.modules):
        if name.startswith(("tokenops_cc", "tokenops_codex", "tokenops_agy")):
            del sys.modules[name]
    monkeypatch.syspath_prepend(str(ROOT / "integrations" / plugin / "scripts"))
    from tokenops_core import settings

    settings.save_config({"saver": True})
    return importlib.import_module(ADAPTERS[plugin])


HUGE = "row\n" * 40_000


def test_gemini_replaces_a_huge_tool_result(monkeypatch):
    hooks = _adapter(monkeypatch, "gemini-cli")
    payload = {
        "session_id": "g1",
        "tool_name": "read_file",
        "tool_input": {"file_path": "big.csv"},
        "tool_response": {"llmContent": HUGE, "returnDisplay": "big"},
    }
    out = hooks.after_tool(payload)
    assert out["decision"] == "deny" and "TokenOps trimmed" in out["reason"]
    assert len(out["reason"]) < len(HUGE) // 10


def test_claude_code_adds_a_note_after_a_huge_tool_result(monkeypatch):
    rtk = _adapter(monkeypatch, "claude-code")
    payload = {
        "session_id": "c1",
        "tool_name": "Read",
        "tool_input": {"file_path": "big.csv"},
        "tool_response": {"file": {"content": HUGE}},
    }
    out = rtk.post_tool_use(payload)
    assert "very large" in out["hookSpecificOutput"]["additionalContext"]


@pytest.mark.parametrize(
    "tool, response, read, size",
    [
        (
            "Bash",
            {"stdout": "", "stderr": "", "interrupted": False, "isImage": False},
            lambda new: new["stdout"] if new["interrupted"] is False else "",
            29_000,  # Bash output past 30,000 chars goes to a file in Claude Code
        ),
        ("mcp__db__query", [{"type": "text", "text": ""}], lambda new: new[0]["text"], 0),
    ],
)
def test_claude_code_replaces_shell_and_mcp_output_in_the_tools_own_shape(
    monkeypatch, tool, response, read, size
):
    rtk = _adapter(monkeypatch, "claude-code")
    text = HUGE[:size] if size else HUGE
    if tool == "Bash":
        response = {**response, "stdout": text}
    else:
        response = [{**response[0], "text": text}]
    out = rtk.post_tool_use(
        {"session_id": "c3", "tool_name": tool, "tool_input": {}, "tool_response": response}
    )
    new = read(out["hookSpecificOutput"]["updatedToolOutput"])
    assert "TokenOps trimmed" in new and len(new) < len(text) // 2


def test_claude_code_leaves_a_shell_result_it_saved_to_a_file(monkeypatch):
    rtk = _adapter(monkeypatch, "claude-code")
    response = {
        "stdout": HUGE[:30_000],
        "persistedOutputPath": "/t/r.txt",
        "persistedOutputSize": 9,
    }
    out = rtk.post_tool_use(
        {"session_id": "c4", "tool_name": "Bash", "tool_input": {}, "tool_response": response}
    )
    assert out is None  # the model reads Claude Code's preview: nothing to trim, nothing saved


def test_codex_replaces_a_huge_command_output(monkeypatch):
    hooks = _adapter(monkeypatch, "codex")
    out = hooks.post_tool_use(
        {
            "session_id": "x1",
            "transcript_path": "",
            "tool_name": "Bash",
            "tool_input": {"command": "python big.py"},
            "tool_response": HUGE,
        }
    )
    assert out["decision"] == "block" and "TokenOps trimmed" in out["reason"]
    assert len(out["reason"]) < len(HUGE) // 10


def test_codex_stops_a_loop(monkeypatch):
    hooks = _adapter(monkeypatch, "codex")
    payload = {"session_id": "x2", "tool_name": "Bash", "tool_input": {"command": "pytest -x"}}
    outs = [hooks.post_tool_use({**payload, "tool_response": "1 failed"}) or {} for _ in range(8)]
    assert any("additionalContext" in o.get("hookSpecificOutput", {}) for o in outs)
    assert any(o.get("continue") is False for o in outs)


def test_antigravity_sees_no_tool_output_so_it_answers_nothing(monkeypatch):
    hooks = _adapter(monkeypatch, "antigravity")
    call = {"name": "run_command", "args": {"CommandLine": "python big.py"}}
    assert hooks.post_tool_use({"conversationId": "a1", "toolCall": call, "error": ""}) is None


def test_claude_code_stops_a_loop(monkeypatch):
    rtk = _adapter(monkeypatch, "claude-code")
    payload = {
        "session_id": "c2",
        "tool_name": "Bash",
        "tool_input": {"command": "pytest -x"},
        "tool_response": {"stdout": "1 failed", "stderr": ""},
    }
    outs = [rtk.post_tool_use(payload) for _ in range(8)]
    assert any(o and "additionalContext" in o.get("hookSpecificOutput", {}) for o in outs)
    assert any(o and o.get("continue") is False for o in outs)


@pytest.mark.parametrize("plugin", ["codex", "antigravity"])
def test_codex_and_antigravity_get_the_spend_cap(monkeypatch, plugin):
    hooks = _adapter(monkeypatch, plugin)
    from tokenops_core import governor, settings
    from tokenops_core.calls import Call

    settings.save_config({"saver": True, "cap": {"usd": 0.5}})
    spent = [Call(ts=time.time(), cost=0.9, model="gpt-5", usage={}, gap=None)]
    monkeypatch.setattr(governor, "session_calls", lambda events: spent)
    if plugin == "codex":
        out = hooks.user_prompt_submit({"session_id": "x", "transcript_path": "", "prompt": "hi"})
        assert out["decision"] == "block" and "$0.90" in out["reason"]
    else:
        out = hooks.pre_invocation({"conversationId": "x", "lastUserInput": "hi"})
        assert out["terminationBehavior"] == "terminate"
        assert "$0.90" in out["injectSteps"][0]["errorMessage"]["userMessage"]


def test_rtk_leaves_powershell_alone_unless_it_is_a_plain_program_call(gov, monkeypatch):
    from tokenops_core import rtk

    monkeypatch.setattr(rtk, "rtk_command", lambda: ["rtk"])

    class Done:
        returncode, stdout = 0, ""

    def fake_run(args, **kw):
        Done.stdout = "rtk " + args[-1]
        return Done

    monkeypatch.setattr(rtk.subprocess, "run", fake_run)
    for cmd in (
        "Get-Content big.log",
        "git log | Select -First 5",
        "ls $env:TEMP",
        "npm test; echo",
    ):
        assert rtk.rewrite(cmd, False, powershell=True) is None
    assert rtk.rewrite("git status", False, powershell=True) == "rtk git status"
    assert rtk.rewrite("Get-Content big.log", False) == "rtk Get-Content big.log"  # POSIX shell
    event = gov.Event(gov.BEFORE_TOOL, "s1", command="Get-Content x", powershell=True)
    assert not gov.handle(event, ALL).command
