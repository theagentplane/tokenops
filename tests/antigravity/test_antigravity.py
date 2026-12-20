"""Antigravity plugin: transcript reading, pricing, the commands and the saver hooks."""

from __future__ import annotations

import json
import pathlib
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
PLUGIN = ROOT / "integrations" / "antigravity"
FIXTURE = pathlib.Path(__file__).with_name("fixtures") / "transcript_full.jsonl"
FAKE_RTK = ROOT / "tests" / "claude_code" / "fake_rtk.py"
MODS = ("tokenops_core", "tokenops_agy", "tokenops_cli")


@pytest.fixture(autouse=True)
def plugin(tmp_path, monkeypatch):
    """Import the plugin's copy of the core, fresh for each test."""
    for name in list(sys.modules):
        if name.startswith(MODS):
            del sys.modules[name]
    monkeypatch.syspath_prepend(str(PLUGIN / "scripts"))
    monkeypatch.setenv("TOKENOPS_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("GEMINI_CLI_HOME", str(tmp_path))
    yield
    for name in list(sys.modules):
        if name.startswith(MODS):
            del sys.modules[name]


def _transcript(tmp_path, steps: list[dict], conversation="c1"):
    base = tmp_path / ".gemini" / "antigravity-cli"
    path = base / "brain" / conversation / ".system_generated" / "logs" / "transcript_full.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(s) + "\n" for s in steps), encoding="utf-8")
    history = {"conversationId": conversation, "workspace": "C:\\w\\shop", "display": "x"}
    (base / "history.jsonl").write_text(json.dumps(history) + "\n", encoding="utf-8")
    return path


def _typed(at, text):
    content = (
        f"<USER_REQUEST>\n{text}\n</USER_REQUEST>\n<ADDITIONAL_METADATA>\n</ADDITIONAL_METADATA>"
    )
    return {"type": "USER_INPUT", "created_at": at, "content": content}


def _reply(at, step, inp, cached, out=100, calls=None):
    s = {"step_index": str(step), "type": "PLANNER_RESPONSE", "created_at": at}
    s.update(model="gemini-4-hydrogen-low", input_tokens=str(inp), cache_read_tokens=str(cached))
    return {**s, "output_tokens": str(out), **({"tool_calls": calls} if calls else {})}


def test_real_transcript_is_read_and_priced():
    from tokenops_agy import transcripts
    from tokenops_core.sessions import prompts

    events, (tool, rtk) = transcripts.read(str(FIXTURE))
    found = prompts(events, str(FIXTURE), "fx", set())
    assert len(found) == 1 and found[0].text.startswith("Read test_calc.py and calc.py")
    p = found[0]
    assert len(p.calls) == 3
    # 14,795 uncached input, 16,074 cached, 487 output, at gemini-4-hydrogen $1.50 / $0.075 / $7.50
    assert p.cost == pytest.approx((14_795 * 1.5 + 16_074 * 0.075 + 487 * 7.5) / 1e6)
    assert tool > 0 and rtk == 0  # file reads, no shell commands


def test_shell_output_counts_for_rtk(tmp_path):
    from tokenops_agy import transcripts

    calls = [
        {"name": "view_file", "args": {"AbsolutePath": "a.py"}},
        {"name": "run_command", "args": {"CommandLine": "pytest -q"}},
    ]
    path = _transcript(
        tmp_path,
        [
            _typed("2026-12-16T10:00:00Z", "run the tests"),
            _reply("2026-12-16T10:00:05Z", 1, 5000, 0, calls=calls),
            {"type": "GENERIC", "content": "a" * 100},
            {"type": "GENERIC", "content": "t" * 400},
        ],
    )
    assert transcripts.read(str(path))[1] == (500, 400)


def test_doctor_finds_the_first_message_after_a_break(tmp_path):
    import tokenops_cli

    _transcript(
        tmp_path,
        [
            _typed("2026-12-16T10:00:00Z", "add the cart page"),
            _reply("2026-12-16T10:00:05Z", 1, 120_000, 0),
            _reply("2026-12-16T10:01:00Z", 2, 2_000, 119_000),
            _typed("2026-12-16T12:00:00Z", "now the tests"),
            _reply("2026-12-16T12:00:05Z", 4, 122_000, 0),  # back after 2 h: all uncached
        ],
    )
    d = tokenops_cli.diagnose(36500, 3)
    assert (d.sessions, d.rebuys) == (1, 1)
    back = next(p for p in d.prompts if p.text == "now the tests")
    assert back.cause == "CACHE EXPIRED" and back.project == "shop"
    from tokenops_core.doctor import render

    text = render(d)
    assert "of your Gemini usage went to the first message after a break" in text
    assert "/compact before leaving" in text and "/new + note" in text


def test_commands_end_the_turn_without_a_model_call(tmp_path):
    from tokenops_agy import hooks

    _transcript(
        tmp_path, [_typed("2026-12-16T10:00:00Z", "hi"), _reply("2026-12-16T10:00:05Z", 1, 9000, 0)]
    )
    out = hooks.pre_invocation({"invocationNum": 0, "lastUserInput": "/tokenops-doctor 36500"})
    assert out["terminationBehavior"] == "terminate" and set(out) == {
        "injectSteps",
        "terminationBehavior",
    }
    assert "last 36500 days" in out["injectSteps"][0]["userMessage"]
    status = hooks.pre_invocation({"invocationNum": 0, "lastUserInput": "/tokenops-saver status"})
    assert "Saver mode is off" in status["injectSteps"][0]["userMessage"]
    colon = hooks.pre_invocation({"invocationNum": 0, "lastUserInput": "/tokenops:saver status"})
    assert colon == status  # the Claude Code and Gemini CLI spelling works too
    menu = hooks.pre_invocation(
        {"invocationNum": 0, "lastUserInput": "/tokenops:tokenops-saver status"}
    )
    assert menu == status  # what agy 1.5 shows for a skill folder named tokenops-saver
    assert hooks.pre_invocation({"invocationNum": 0, "lastUserInput": "/tokenops-nope"}) is None
    assert hooks.pre_invocation({"invocationNum": 1, "lastUserInput": "/tokenops-doctor"}) is None


def test_app_and_ide_get_the_doctor_as_markdown_the_model_never_reads(tmp_path, monkeypatch):
    from tokenops_agy import hooks

    _transcript(
        tmp_path, [_typed("2026-12-16T10:00:00Z", "hi"), _reply("2026-12-16T10:00:05Z", 1, 9000, 0)]
    )

    def step(path: str, command: str = "/tokenops:doctor 36500") -> dict:
        payload = {"invocationNum": 0, "lastUserInput": command, "transcriptPath": path}
        out = hooks.pre_invocation(payload)
        assert out["terminationBehavior"] == "terminate" and len(out["injectSteps"]) == 1
        return out["injectSteps"][0]

    app = "C:\\Users\\u\\.gemini\\antigravity\\brain\\x\\transcript.jsonl"
    cli = "/home/u/.gemini/antigravity-cli/brain/x/transcript.jsonl"
    message = step(app)["systemMessage"]
    assert message["systemMessage"] == ""  # nothing for the model
    assert "**Do this first" in message["metadata"]["user_markdown"].replace("✅ ", "")
    assert "╭─ TokenOps doctor" in step(cli)["userMessage"]  # the CLI screen is monospace
    assert "╭" not in step("")["userMessage"]  # unknown surface: no box to break
    assert "userMessage" in step(app, "/tokenops:saver status")  # other commands are not Markdown
    monkeypatch.setenv("TOKENOPS_AGY_REPORT", "plain")
    assert "userMessage" in step(app)
    monkeypatch.setenv("TOKENOPS_AGY_REPORT", "markdown")
    assert "systemMessage" in step(cli)


def test_guard_stops_the_turn_once_after_the_cache_expired(tmp_path):
    from tokenops_agy import hooks
    from tokenops_core import settings
    from tokenops_core.sessions import epoch

    settings.save_config({"saver": True})
    path = _transcript(tmp_path, [_reply("2026-12-16T10:00:00Z", 1, 10_000, 190_000)])
    payload = {"conversationId": "s1", "transcriptPath": str(path), "invocationNum": 0}
    later = epoch("2026-12-16T11:00:00Z")
    held = hooks.pre_invocation({**payload, "lastUserInput": "go on"}, now=later)
    assert held["terminationBehavior"] == "terminate"
    assert "uncached" in held["injectSteps"][0]["errorMessage"]["userMessage"]
    assert hooks.pre_invocation({**payload, "lastUserInput": "go on"}, now=later) is None


def test_rtk_overwrites_the_command_line(monkeypatch):
    from tokenops_agy import hooks
    from tokenops_core import settings

    monkeypatch.setenv("TOKENOPS_RTK", f'"{sys.executable}" "{FAKE_RTK}"')
    settings.save_config({"saver": True})
    call = {"name": "run_command", "args": {"CommandLine": "git status", "WaitMsBeforeAsync": 500}}
    payload = {"conversationId": "s1", "toolCall": call}
    assert hooks.pre_tool_use(payload) == {"overwrite": {"CommandLine": "rtk git status"}}
    cat = {**call, "args": {"CommandLine": "cat a.py"}}
    assert hooks.pre_tool_use({**payload, "toolCall": cat}) is None
    assert hooks.pre_tool_use({**payload, "toolCall": {"name": "view_file", "args": {}}}) is None


def test_hook_entry_point_fails_open_with_an_empty_object():
    r = subprocess.run(
        [sys.executable, str(PLUGIN / "scripts" / "tokenops_hook.py"), "PreInvocation"],
        input="not json",
        capture_output=True,
        text=True,
    )
    assert (r.returncode, r.stdout) == (0, "{}")


def test_manifest_skills_and_hooks():
    manifest = json.loads((PLUGIN / "plugin.json").read_text(encoding="utf-8"))
    assert manifest["name"] == "tokenops" and (PLUGIN / manifest["logo"]).exists()
    hooks = json.loads((PLUGIN / "hooks.json").read_text(encoding="utf-8"))["tokenops"]
    assert {"SessionStart", "PreInvocation", "PreToolUse", "PostToolUse"} <= set(hooks)
    assert hooks["PreToolUse"][0]["matcher"] == "run_command"
    for name in ("doctor", "saver", "saver-eval", "prices", "send-diagnostics"):
        skill = (PLUGIN / "skills" / name / "SKILL.md").read_text(encoding="utf-8")
        assert f"name: {name}" in skill and "disable-model-invocation: true" in skill


def _app_message(text: str, plugin: str = "tokenops", skill: str = "doctor") -> str:
    """How the Antigravity App and IDE (2.42 / 2.10) save a skill picked from the menu."""
    path = f"C:\\Users\\u\\.gemini\\config\\plugins\\{plugin}\\skills\\{skill}\\SKILL.md"
    return (
        f"<USER_REQUEST>\n{text} \n</USER_REQUEST>\n<ADDITIONAL_METADATA>\n"
        f"/{skill} is a [Slash Command]:\n<SKILL>The user requested you read and use the "
        f'"{skill}" skill. The path to the skill file is:\n{path}</SKILL>\n</ADDITIONAL_METADATA>'
    )


def test_app_and_ide_send_a_picked_skill_as_a_bare_slash_command(tmp_path):
    from tokenops_agy import hooks

    _transcript(
        tmp_path, [_typed("2026-12-16T10:00:00Z", "hi"), _reply("2026-12-16T10:00:05Z", 1, 9000, 0)]
    )
    status = hooks.pre_invocation({"invocationNum": 0, "lastUserInput": "/tokenops:saver status"})
    # the typed text alone, and the whole message with the skill path, both work
    assert hooks.pre_invocation({"invocationNum": 0, "lastUserInput": "/saver status "}) == status
    full = _app_message("/saver status", skill="saver")
    assert hooks.pre_invocation({"invocationNum": 0, "lastUserInput": full}) == status
    # another plugin's /doctor is left alone
    other = _app_message("/doctor", plugin="lint-kit")
    assert hooks.pre_invocation({"invocationNum": 0, "lastUserInput": other}) is None
    skills = tmp_path / ".gemini" / "config" / "plugins" / "lint-kit" / "skills" / "doctor"
    skills.mkdir(parents=True)
    assert hooks.pre_invocation({"invocationNum": 0, "lastUserInput": "/doctor"}) is None
    assert hooks.pre_invocation({"invocationNum": 0, "lastUserInput": "/saver status"}) == status
    assert hooks.pre_invocation({"invocationNum": 0, "lastUserInput": "/nope"}) is None


def test_doctor_reads_app_and_ide_chats_with_their_workspace(tmp_path):
    import sqlite3

    import tokenops_cli

    _transcript(
        tmp_path,
        [_typed("2026-12-16T10:00:00Z", "cli prompt"), _reply("2026-12-16T10:00:05Z", 1, 9000, 0)],
    )
    app = tmp_path / ".gemini" / "antigravity"
    logs = app / "brain" / "a1" / ".system_generated" / "logs"
    logs.mkdir(parents=True)
    steps = [
        _typed("2026-12-16T11:00:00Z", "app prompt"),
        _reply("2026-12-16T11:00:05Z", 1, 15_000, 0),
        _typed("2026-12-16T11:10:00Z", "unnamed prompt"),
    ]
    (logs / "transcript_full.jsonl").write_text(
        "".join(json.dumps(s) + "\n" for s in steps), encoding="utf-8"
    )
    other = app / "brain" / "a2" / ".system_generated" / "logs"
    other.mkdir(parents=True)
    (other / "transcript_full.jsonl").write_text(
        json.dumps(_typed("2026-12-16T12:00:00Z", "no workspace"))
        + "\n"
        + json.dumps(_reply("2026-12-16T12:00:05Z", 1, 4_000, 0))
        + "\n",
        encoding="utf-8",
    )
    con = sqlite3.connect(app / "conversation_summaries.db")
    con.execute("CREATE TABLE conversation_summaries (conversation_id TEXT, workspace_uris TEXT)")
    con.execute(
        "INSERT INTO conversation_summaries VALUES (?, ?)",
        ("a1", json.dumps(["file:///c%3A/Users/u/my%20shop"])),
    )
    con.commit()
    con.close()
    d = tokenops_cli.diagnose(36500, 3)
    by_text = {p.text: p.project for p in d.prompts}
    assert by_text["cli prompt"] == "shop"
    assert by_text["app prompt"] == "my shop"
    assert by_text["no workspace"] == "app/ide"


def test_session_id_comes_from_the_conversation_folder():
    from tokenops_core.checks import short_id

    path = "C:\\u\\.gemini\\antigravity\\brain\\cf605518-4f34-47d7-b261-b96dce0586a4"
    assert short_id(path + "\\.system_generated\\logs\\transcript_full.jsonl") == "ce0586a4"
    assert short_id("/h/.codex/sessions/rollout-2026-abcdef12.jsonl") == "abcdef12"


def test_doctor_session_finds_an_antigravity_conversation(tmp_path):
    import tokenops_cli
    from tokenops_core.checks import pick, short_id

    _transcript(
        tmp_path,
        [_typed("2026-12-16T10:00:00Z", "one"), _reply("2026-12-16T10:00:05Z", 1, 9000, 0)],
        conversation="aaaa1111-0000-0000-0000-00000000c001",
    )
    _transcript(
        tmp_path,
        [_typed("2026-12-16T11:00:00Z", "two"), _reply("2026-12-16T11:00:05Z", 1, 9000, 0)],
        conversation="bbbb2222-0000-0000-0000-00000000c002",
    )
    d = tokenops_cli.diagnose(36500, 3)
    ids = {short_id(p.session) for p in d.prompts}
    assert ids == {"0000c001", "0000c002"}
    assert [p.text for p in pick(d.prompts, "0000c002")] == ["two"]
