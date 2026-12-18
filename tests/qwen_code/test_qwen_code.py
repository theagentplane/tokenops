"""Qwen Code extension: chat log reading, the doctor and the saver hooks.

The fixture is a session Qwen Code 0.30.6 wrote, and the hook payloads have the fields it sent,
with paths and long outputs shortened.
"""

from __future__ import annotations

import json
import pathlib
import shutil
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
EXT = ROOT / "integrations" / "qwen-code"
FIXTURE = pathlib.Path(__file__).with_name("fixtures") / "session.jsonl"
FAKE_RTK = ROOT / "tests" / "claude_code" / "fake_rtk.py"
MODS = ("tokenops_core", "tokenops_engine", "tokenops_qwen", "tokenops_cli")


def _purge() -> None:
    for name in list(sys.modules):
        if name.startswith(MODS):
            del sys.modules[name]


@pytest.fixture(autouse=True)
def plugin(tmp_path, monkeypatch):
    _purge()
    monkeypatch.syspath_prepend(str(EXT / "scripts"))
    monkeypatch.setenv("TOKENOPS_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("QWEN_HOME", str(tmp_path / ".qwen"))
    monkeypatch.delenv("QWEN_RUNTIME_DIR", raising=False)
    yield
    _purge()


@pytest.fixture
def session(tmp_path):
    folder = tmp_path / ".qwen" / "projects" / "shop" / "chats"
    folder.mkdir(parents=True)
    return shutil.copy(FIXTURE, folder / "ed214cb2.jsonl")


def _payload(event: str, **fields) -> dict:
    return {
        "session_id": "ed214cb2",
        "transcript_path": "",
        "cwd": "/home/me/shop",
        "hook_event_name": event,
        "permission_mode": "auto-edit",
        "prompt_id": "ed214cb2########0",
        **fields,
    }


def _shell(event: str, command: str, output: str | None = None) -> dict:
    fields: dict = {"tool_name": "run_shell_command", "tool_input": {"command": command}}
    if output is not None:
        fields["tool_response"] = {"llmContent": output, "returnDisplay": output[:100]}
    return _payload(event, **fields)


def test_real_session_is_read(session):
    from tokenops_core.sessions import prompts
    from tokenops_qwen import chats

    events, (tool, rtk), cwd = chats.read(str(session))
    found = prompts(events, str(session), "shop", set())
    assert cwd == "/home/me/shop"
    assert [p.text for p in found] == ["LIVETEST run it"]  # Qwen Code's own context is no prompt
    assert len(found[0].calls) == 3
    assert found[0].calls[0].usage == {
        "input_tokens": 3000,
        "cache_read_input_tokens": 9000,
        "output_tokens": 20,
    }
    assert tool > rtk > 0  # git status counts for RTK, python -c does not


def test_output_tokens_come_from_the_total():
    """OpenAI-style providers count reasoning inside the reply, Gemini-style ones beside it."""
    from tokenops_qwen.chats import usage

    inside = {"promptTokenCount": 100, "candidatesTokenCount": 50, "thoughtsTokenCount": 30}
    assert usage({**inside, "totalTokenCount": 150})["output_tokens"] == 50
    assert usage({**inside, "totalTokenCount": 180})["output_tokens"] == 80


@pytest.mark.parametrize("typed", ["/tokenops:doctor 36500", "TokenOps command: doctor 36500"])
def test_the_doctor_command_is_answered_by_the_hook(session, typed):
    """Qwen Code passes the prompt as typed, not the command file's text."""
    from tokenops_qwen import hooks

    out = hooks.user_prompt_submit(_payload("UserPromptSubmit", prompt=typed))
    assert out["decision"] == "block" and "Why am I hitting my limit?" in out["reason"]
    assert "last 36500 days" in out["reason"] and "LIVETEST" in out["reason"]
    assert hooks.user_prompt_submit(_payload("UserPromptSubmit", prompt="fix the bug")) is None


def test_rtk_rewrites_the_command_and_leaves_permission_to_qwen(monkeypatch):
    from tokenops_core import settings
    from tokenops_qwen import hooks

    monkeypatch.setenv("TOKENOPS_RTK", f'"{sys.executable}" "{FAKE_RTK}"')
    settings.save_config({"saver": True, "decisions": {"rtk": "on"}})
    out = hooks.pre_tool_use(_shell("PreToolUse", "git status"))["hookSpecificOutput"]
    assert out["updatedInput"] == {"command": "rtk git status"}
    assert "permissionDecision" not in out


def test_a_huge_result_is_trimmed():
    from tokenops_core import settings
    from tokenops_qwen import hooks

    settings.save_config({"saver": True})
    huge = "row of output\n" * 6000
    out = hooks.post_tool_use(_shell("PostToolUse", "python big.py", huge))
    text = out["hookSpecificOutput"]["updatedToolOutput"]["llmContent"]
    assert "TokenOps trimmed this output" in text and len(text) < len(huge) // 5


def test_a_result_with_an_image_is_never_replaced():
    from tokenops_core import settings
    from tokenops_qwen import hooks

    settings.save_config({"saver": True})
    parts = [{"inlineData": {"data": "A" * 200_000}}]
    payload = _payload("PostToolUse", tool_name="read_file", tool_input={"path": "a.png"})
    out = hooks.post_tool_use({**payload, "tool_response": {"llmContent": parts}})
    assert "updatedToolOutput" not in (out or {}).get("hookSpecificOutput", {})


def test_the_spend_cap_holds_the_prompt_once(session):
    from tokenops_core import settings
    from tokenops_qwen import hooks

    settings.save_config({"saver": True, "cap": {"usd": 0.001, "per": "session"}})
    payload = _payload("UserPromptSubmit", prompt="go on")
    payload["transcript_path"] = str(session)
    held = hooks.user_prompt_submit(payload, now=1797580693.0)
    assert held["decision"] == "block" and "your cap is $0.00" in held["reason"]
    assert hooks.user_prompt_submit(payload, now=1797580693.0) is None


def test_saver_off_does_nothing():
    from tokenops_qwen import hooks

    assert hooks.pre_tool_use(_shell("PreToolUse", "git status")) is None
    assert hooks.post_tool_use(_shell("PostToolUse", "python big.py", "row\n" * 50_000)) is None


def test_manifest_hooks_and_commands():
    manifest = json.loads((EXT / "qwen-extension.json").read_text(encoding="utf-8"))
    assert manifest["name"] == "tokenops"
    hooks = json.loads((EXT / "hooks" / "hooks.json").read_text(encoding="utf-8"))["hooks"]
    assert set(hooks) == {"SessionStart", "UserPromptSubmit", "PreToolUse", "PostToolUse"}
    for name in ("doctor", "saver", "prices"):
        text = (EXT / "commands" / "tokenops" / f"{name}.md").read_text(encoding="utf-8")
        assert f"TokenOps command: {name} {{{{args}}}}" in text


def test_hook_entry_point_fails_open():
    r = subprocess.run(
        [sys.executable, str(EXT / "scripts" / "tokenops_hook.py"), "UserPromptSubmit"],
        input="not json",
        capture_output=True,
        text=True,
    )
    assert (r.returncode, r.stdout) == (0, "")
