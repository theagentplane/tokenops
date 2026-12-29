"""Copilot CLI plugin: reading Copilot CLI's session logs, pricing, the doctor and the saver hooks."""

from __future__ import annotations

import json
import pathlib
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
EXT = ROOT / "integrations" / "copilot-cli"
FAKE_RTK = ROOT / "tests" / "claude_code" / "fake_rtk.py"
MODS = ("tokenops_core", "tokenops_engine", "tokenops_copilot", "tokenops_cli")


@pytest.fixture(autouse=True)
def plugin(tmp_path, monkeypatch):
    """Import the plugin's copy of the core, fresh for each test."""
    for name in list(sys.modules):
        if name.startswith(MODS):
            del sys.modules[name]
    monkeypatch.syspath_prepend(str(EXT / "scripts"))
    monkeypatch.setenv("TOKENOPS_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("COPILOT_HOME", str(tmp_path / ".copilot"))
    yield
    for name in list(sys.modules):
        if name.startswith(MODS):
            del sys.modules[name]


def _ev(kind: str, ts: str, **data) -> dict:
    return {"type": kind, "data": data, "id": f"{kind}-{ts}", "timestamp": ts}


def _call(ts, model, inp, read=0, write=0, out=100, agent=None):
    usage = {
        "model": model,
        "inputTokens": inp,
        "cacheReadTokens": read,
        "cacheWriteTokens": write,
        "outputTokens": out,
        "accounting": {"usageId": f"u-{ts}"},
        **({"agentId": agent} if agent else {}),
    }
    return _ev("session.usage_record", ts, usage=usage)


def _session(tmp_path, rows, sid="s1", cwd="C:\\work\\shop"):
    path = tmp_path / ".copilot" / "session-state" / sid / "events.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    start = _ev("session.start", "2026-12-16T09:59:59Z", sessionId=sid, context={"cwd": cwd})
    path.write_text("".join(json.dumps(r) + "\n" for r in [start, *rows]), encoding="utf-8")
    return path


def test_session_is_read_and_priced(tmp_path):
    from tokenops_copilot import events
    from tokenops_core.prices import price_for
    from tokenops_core.sessions import prompts

    path = _session(
        tmp_path,
        [
            _ev("user.message", "2026-12-16T10:00:00Z", content="add the cart page"),
            _call("2026-12-16T10:00:05Z", "claude-sonnet-5.5", 20_000, read=12_000, out=300),
            _ev(
                "tool.execution_start",
                "2026-12-16T10:00:06Z",
                toolCallId="c1",
                toolName="powershell",
                arguments={"command": "git status"},
            ),
            _ev(
                "tool.execution_complete",
                "2026-12-16T10:00:07Z",
                toolCallId="c1",
                result={"content": "x" * 400},
            ),
            _ev(
                "tool.execution_start",
                "2026-12-16T10:00:08Z",
                toolCallId="c2",
                toolName="view",
                arguments={"path": "a.py"},
            ),
            _ev(
                "tool.execution_complete",
                "2026-12-16T10:00:09Z",
                toolCallId="c2",
                result={"content": "y" * 100},
            ),
            _call("2026-12-16T10:00:10Z", "claude-sonnet-5.5", 21_000, read=20_000, out=50),
        ],
    )
    events_, (tool, rtk), cwd = events.read(str(path))
    found = prompts(events_, str(path), "shop", set())
    assert cwd == "C:\\work\\shop"
    assert [p.text for p in found] == ["add the cart page"]
    assert [c.model for c in found[0].calls] == ["claude-sonnet-5-5"] * 2  # dots become dashes
    p = price_for("claude-sonnet-5-5")[0]
    want = (9_000 * p["input"] + 32_000 * p["cache_read"] + 350 * p["output"]) / 1e6
    assert found[0].cost == pytest.approx(want)
    assert (tool, rtk) == (500, 400)


def test_subagent_calls_and_tokenops_reports(tmp_path):
    from tokenops_copilot import events

    path = _session(
        tmp_path,
        [
            _ev("user.message", "2026-12-16T10:00:00Z", content="review it"),
            _call("2026-12-16T10:00:05Z", "gpt-6-sol", 5_000),
            _call("2026-12-16T10:00:06Z", "gpt-6-sol", 6_000, agent="explore-1"),
            _ev("user.message", "2026-12-16T10:01:00Z", content="TokenOps doctor report"),
        ],
    )
    typed = [e for e in events.read(str(path))[0] if hasattr(e, "text")]
    used = [e for e in events.read(str(path))[0] if hasattr(e, "usage")]
    assert [t.text for t in typed] == ["review it"]
    assert [u.sub for u in used] == [False, True]


def test_vscode_chats_count_with_cli_sessions(tmp_path):
    """VS Code's Copilot agent writes to the same folder, with a model the price book lacks."""
    from datetime import datetime, timezone

    from tokenops_copilot import events

    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    _session(
        tmp_path,
        [_ev("user.message", now, content="from the CLI"), _call(now, "claude-sonnet-5.5", 9_000)],
        sid="cli",
    )
    log = _session(
        tmp_path,
        [
            _ev("hook.start", now, hookType="sessionStart", input={"source": "new"}),
            _ev("user.message", now, content="from VS Code"),
            _call(f"{now[:-1]}.5Z", "mai-code-2-flash", 17_206, read=5_632, out=28),
        ],
        sid="vscode",
    )
    (log.parent / "workspace.yaml").write_text("client_name: vscode-agent-host\n", encoding="utf-8")
    (tmp_path / ".copilot" / "session-state" / "never-prompted").mkdir()

    found = {p.text: p for p in events.find(days=1)[1]}
    assert set(found) == {"from the CLI", "from VS Code"}
    assert [c.model for c in found["from VS Code"].calls] == ["mai-code-2-flash"]
    assert found["from VS Code"].cost > 0


def test_doctor_report_names_copilot_commands(tmp_path):
    import tokenops_cli
    from tokenops_core.doctor import render

    _session(
        tmp_path,
        [
            _ev("user.message", "2026-12-16T10:00:00Z", content="add the cart page"),
            _call("2026-12-16T10:00:05Z", "claude-sonnet-5.5", 120_000),
        ],
    )
    text = render(tokenops_cli.diagnose(36500, 3))
    assert "Why am I hitting my limit?" in text and "add the cart page" in text
    assert "/tokenops-saver on" in text and "Copilot" in text


def test_the_prompt_hook_cannot_hold_a_message():
    from tokenops_copilot import hooks
    from tokenops_core.governor import Can

    assert Can.BLOCK not in hooks.CAN and Can.STOP not in hooks.CAN
    assert set(hooks.HANDLERS) == {
        "sessionStart",
        "userPromptSubmitted",
        "preToolUse",
        "postToolUse",
    }


def test_rtk_rewrites_programs_but_not_powershell_cmdlets(monkeypatch):
    from tokenops_copilot import hooks
    from tokenops_core import settings

    monkeypatch.setenv("TOKENOPS_RTK", f'"{sys.executable}" "{FAKE_RTK}"')
    settings.save_config({"saver": True, "savers": {"rtk": "on"}})
    args = {"command": "git status", "description": "status", "mode": "sync"}
    payload = {"sessionId": "s1", "toolName": "powershell", "toolArgs": args}
    out = hooks.pre_tool_use(payload)
    assert out == {"modifiedArgs": {**args, "command": "rtk git status"}}  # other args kept
    assert "permissionDecision" not in out  # the user's own permission rules still apply
    for cmd in ("Get-Content big.log", "git status | Select-Object -First 3", "Get-ChildItem"):
        assert hooks.pre_tool_use({**payload, "toolArgs": {"command": cmd}}) is None
    assert (
        hooks.pre_tool_use({**payload, "toolName": "bash", "toolArgs": {"command": "ls"}})
        is not None
    )
    assert hooks.pre_tool_use({**payload, "toolName": "view"}) is None


def test_oversized_tool_output_is_trimmed():
    from tokenops_copilot import hooks
    from tokenops_core import settings

    settings.save_config({"saver": True})
    text = "\n".join(f"line {i} " + "word " * 20 for i in range(4000))
    out = hooks.post_tool_use(
        {
            "sessionId": "s1",
            "toolName": "view",
            "toolArgs": {"path": "big.log"},
            "toolResult": {"resultType": "success", "textResultForLlm": text},
        }
    )
    new = out["modifiedResult"]
    assert new["resultType"] == "success" and len(new["textResultForLlm"]) < len(text) / 4


def test_saver_off_does_nothing():
    from tokenops_copilot import hooks

    text = "x" * 200_000
    payload = {
        "sessionId": "s1",
        "toolName": "view",
        "toolArgs": {},
        "toolResult": {"resultType": "success", "textResultForLlm": text},
    }
    assert hooks.post_tool_use(payload) is None


def test_hook_entry_point_fails_open():
    r = subprocess.run(
        [sys.executable, str(EXT / "scripts" / "tokenops_hook.py"), "preToolUse"],
        input="not json",
        capture_output=True,
        text=True,
    )
    assert (r.returncode, r.stdout) == (0, "")  # a non-zero exit would deny the tool


def test_manifest_hooks_and_skills():
    manifest = json.loads((EXT / "plugin.json").read_text(encoding="utf-8"))
    # Agent Plugins v1.0.0, which awesome-copilot's intake checks: a $schema and no skills/hooks
    # fields. Copilot finds each skills/NAME/SKILL.md and com.github.copilot/hooks/hooks.json by location.
    assert manifest["$schema"] == "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json"
    assert manifest["name"] == "tokenops" and "skills" not in manifest and "hooks" not in manifest
    hooks_file = EXT / "com.github.copilot" / "hooks" / "hooks.json"
    hooks = json.loads(hooks_file.read_text(encoding="utf-8"))
    assert hooks["version"] == 1
    assert set(hooks["hooks"]) == {
        "sessionStart",
        "userPromptSubmitted",
        "preToolUse",
        "postToolUse",
    }
    for entries in hooks["hooks"].values():
        for e in entries:
            assert "tokenops_hook.py" in e["bash"] and "|| true" in e["bash"]
            assert 'tokenops.cmd" hook' in e["powershell"]
    for name in ("tokenops-doctor", "tokenops-saver", "tokenops-prices"):
        skill = (EXT / "skills" / name / "SKILL.md").read_text(encoding="utf-8")
        assert f"name: {name}" in skill and "SKILL_DIR/../../bin/tokenops.cmd" in skill
    cmd = (EXT / "bin" / "tokenops.cmd").read_bytes()
    assert b"\r\n" in cmd and b"if defined HOOK exit /b 0" in cmd


def test_copilots_marketplace_file_names_this_plugin():
    """Without it, Copilot reads .claude-plugin/ and installs the Claude Code plugin."""
    market = json.loads((ROOT / ".github" / "plugin" / "marketplace.json").read_text("utf-8"))
    assert [p["source"] for p in market["plugins"]] == ["./integrations/copilot-cli"]
    assert (market["name"], market["plugins"][0]["name"]) == ("tokenops", "tokenops")


def _billed(ts, model, inp, read, out, rates=(10_000_000_000, 1_000_000_000, 50_000_000_000)):
    """A usage record as Copilot writes it today, with the AI credits it was billed."""
    row = _call(ts, model, inp, read=read, out=out)
    kinds = ("input", "cache_read", "output")
    counts = (inp - read, read, out)
    details = [
        {"batchSize": 1_000_000, "costPerBatch": r, "tokenCount": n, "tokenType": k, "model": model}
        for k, r, n in zip(kinds, rates, counts)
    ]
    nano = sum(r * n // 1_000_000 for r, n in zip(rates, counts))
    row["data"]["usage"].update(
        aiCreditsStatus="complete",
        copilotUsage={"tokenDetails": details, "totalNanoAiu": nano},
    )
    return row


def test_billed_ai_credits_replace_list_prices(tmp_path):
    """The record from a real VS Code chat: 10,550 new, 6,656 cached, 72 out = 115,756,000 nano."""
    from tokenops_copilot import events
    from tokenops_core.cost import breakdown
    from tokenops_core.prices import price_for
    from tokenops_core.sessions import prompts
    from tokenops_core.usage import Response

    path = _session(
        tmp_path,
        [
            _ev("user.message", "2026-12-16T10:00:00Z", content="add the cart page"),
            _billed("2026-12-16T10:00:05Z", "mai-code-2-flash", 17_206, 6_656, 72),
            _call("2026-12-16T10:00:09Z", "mai-code-2-flash", 17_000, read=16_000, out=50),
        ],
    )
    events_, _, _ = events.read(str(path))
    calls = prompts(events_, str(path), "shop", set())[0].calls
    assert calls[0].usage["billed_usd"] == pytest.approx(0.00115756)
    assert calls[0].cost == pytest.approx(0.00115756)
    row, known = price_for("mai-code-2-flash")  # learned from the log, no longer flagged
    assert known and row == pytest.approx({"input": 0.10, "cache_read": 0.01, "output": 0.50})
    # the call without credits is priced at the learned rates, not as Claude Sonnet
    assert calls[1].cost == pytest.approx((1_000 * 0.10 + 16_000 * 0.01 + 50 * 0.50) / 1e6)
    b = breakdown([Response(c.model, c.usage, None, False) for c in calls])
    assert b["billed_responses"] == 1 and b["billed_usd"] == pytest.approx(0.00115756)
    assert b["unpriced_models"] == []
    parts = sum(b[k] for k in ("cost_input", "cost_output", "cost_cache_read", "cost_cache_write"))
    assert parts == pytest.approx(b["cost_usd"])


def test_incomplete_credits_fall_back_to_list_prices(tmp_path):
    from tokenops_copilot import events

    row = _billed("2026-12-16T10:00:05Z", "claude-sonnet-5.5", 20_000, 12_000, 300)
    row["data"]["usage"]["aiCreditsStatus"] = "pending"
    path = _session(tmp_path, [_ev("user.message", "2026-12-16T10:00:00Z", content="x"), row])
    used = [e for e in events.read(str(path))[0] if hasattr(e, "usage")]
    assert "billed_usd" not in used[0].usage


def test_doctor_report_shows_ai_credits(tmp_path):
    import tokenops_cli
    from tokenops_core.doctor import render

    _session(
        tmp_path,
        [
            _ev("user.message", "2026-12-16T10:00:00Z", content="add the cart page"),
            _billed(
                "2026-12-16T10:00:05Z",
                "claude-sonnet-5.5",
                120_000,
                0,
                2_000,
                rates=(200_000_000_000, 10_000_000_000, 1_000_000_000_000),
            ),
        ],
    )
    text = render(tokenops_cli.diagnose(36500, 3))
    # 120k * 200 + 2k * 1000 credits per million = 24 + 2 = 26 AI credits
    assert "26 AI credits ($0.26) as Copilot billed it" in text
    assert "paid 26 AI credits ($0.26)" in text
    assert "AI credits are what Copilot recorded for each call, at $0.01 each." in text
    assert "API list prices" not in text


def test_doctor_report_says_how_much_is_list_priced(tmp_path):
    import tokenops_cli
    from tokenops_core.doctor import render

    _session(
        tmp_path,
        [
            _ev("user.message", "2026-12-16T10:00:00Z", content="add the cart page"),
            _billed(
                "2026-12-16T10:00:05Z",
                "gpt-6-sol",
                100_000,
                0,
                0,
                rates=(200_000_000_000, 20_000_000_000, 1_000_000_000_000),
            ),
            _call("2026-12-16T10:00:09Z", "gpt-6-sol", 100_000),
        ],
    )
    text = render(tokenops_cli.diagnose(36500, 3))
    assert "of it at API list prices" in text
    assert "Calls the log has no AI credits for (1 of 2) are priced at API list prices." in text


def _cached(ts, model, inp, read=0, expires=None, ttl=None):
    row = _call(ts, model, inp, read=read)
    if expires:
        row["data"]["usage"]["cacheExpiresAt"] = expires
    if ttl:
        row["data"]["usage"]["cacheTtlSeconds"] = ttl
    return row


def test_cache_lifetime_is_read_per_call(tmp_path):
    """Copilot logs a 30-minute cache: a 12-minute pause is no break, a 40-minute one is (b15)."""
    from tokenops_copilot import events
    from tokenops_core.sessions import prompts

    path = _session(
        tmp_path,
        [
            _ev("user.message", "2026-12-16T10:00:00Z", content="start"),
            # Stamped at the end of the call; Copilot counts the lifetime from its start.
            _cached("2026-12-16T10:00:05Z", "gpt-6-luna", 80_000, expires="2026-12-16T10:30:02Z"),
            _ev("user.message", "2026-12-16T10:12:00Z", content="after 12 minutes"),
            _cached("2026-12-16T10:12:05Z", "gpt-6-luna", 81_000, read=79_000),
            _ev("user.message", "2026-12-16T10:52:00Z", content="after 40 minutes"),
            _cached("2026-12-16T10:52:05Z", "gpt-6-luna", 82_000),
        ],
    )
    evs, _, _ = events.read(str(path))
    assert [e.ttl for e in evs if hasattr(e, "usage")] == [1800, None, None]
    calls = [c for p in prompts(evs, str(path), "shop", set()) for c in p.calls]
    # Records without a lifetime fall back to OpenAI's default for GPT-5.6 and later: 30 min.
    assert [c.ttl for c in calls] == [1800, 1800, 1800]
    assert [c.expired for c in calls] == [False, False, True]


def test_cache_lifetime_falls_back_to_the_checkpoint(tmp_path):
    """A model Copilot names only in a checkpoint's modelCacheState gets that lifetime."""
    from tokenops_copilot import events
    from tokenops_core.sessions import prompts

    path = _session(
        tmp_path,
        [
            _ev("user.message", "2026-12-16T10:00:00Z", content="start"),
            _cached("2026-12-16T10:00:05Z", "mai-code-2-flash", 80_000),
            _ev("user.message", "2026-12-16T10:20:00Z", content="after 20 minutes"),
            _cached("2026-12-16T10:20:05Z", "mai-code-2-flash", 81_000),
            _ev(
                "session.usage_checkpoint",
                "2026-12-16T10:21:00Z",
                modelCacheState=[{"modelId": "mai-code-2-flash", "cacheTtlSeconds": 1800}],
            ),
        ],
    )
    evs, _, _ = events.read(str(path))
    calls = [c for p in prompts(evs, str(path), "shop", set()) for c in p.calls]
    assert [c.ttl for c in calls] == [1800, 1800]
    assert not any(c.expired for c in calls)  # with the old 5-minute guess, this was a break


def test_unknown_lifetime_keeps_the_surface_default(tmp_path):
    from tokenops_copilot import events
    from tokenops_core.sessions import prompts

    path = _session(
        tmp_path,
        [
            _ev("user.message", "2026-12-16T10:00:00Z", content="start"),
            _cached("2026-12-16T10:00:05Z", "mai-code-2-flash", 80_000),
            _ev("user.message", "2026-12-16T10:20:00Z", content="after 20 minutes"),
            _cached("2026-12-16T10:20:05Z", "mai-code-2-flash", 81_000),
        ],
    )
    evs, _, _ = events.read(str(path))
    calls = [c for p in prompts(evs, str(path), "shop", set()) for c in p.calls]
    assert [c.ttl for c in calls] == [300, 300]
    assert calls[1].expired


def test_sessions_are_named_by_their_folder(tmp_path):
    """Every Copilot log is events.jsonl, so the sessions table shows the folder's id (b14)."""
    from tokenops_core import checks
    from tokenops_core.calls import Prompt, new_call

    paths = [
        str(tmp_path / "session-state" / sid / "events.jsonl")
        for sid in ("0b107252-f594-4eda-8d69-da70f33e344f", "9a1c3e55-1111-4bbb-8ccc-0123abcd9999")
    ]
    usage = {"input_tokens": 1000, "output_tokens": 10}
    ps = [Prompt(1.0, "hi", "shop", p, [new_call(1.0, "gpt-6-luna", usage, None)]) for p in paths]
    rows = checks.by_session(ps)
    assert sorted(r.short for r in rows) == ["abcd9999", "f33e344f"]
    assert checks.pick(ps, "f33e344f") == [ps[0]]
    assert checks.pick(ps, "events") == []
