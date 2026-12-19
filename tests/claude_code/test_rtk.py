"""Claude Code plugin: smart RTK."""

from __future__ import annotations

import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "integrations" / "claude-code" / "scripts"))

from tokenops_cc import rtk, settings  # noqa: E402

FAKE = pathlib.Path(__file__).with_name("fake_rtk.py")


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("TOKENOPS_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))  # no RTK hook installed
    monkeypatch.setenv("TOKENOPS_RTK", f'"{sys.executable}" "{FAKE}"')
    settings.save_config({"saver": True})


def _bash(command, **extra):
    return {"session_id": "s1", "tool_name": "Bash", "tool_input": {"command": command, **extra}}


def test_rewrites_commands_rtk_compacts_and_keeps_the_other_input_fields():
    out = rtk.pre_tool_use(_bash("git status", timeout=1000))
    assert out["hookSpecificOutput"]["updatedInput"] == {
        "command": "rtk git status",
        "timeout": 1000,
    }


def test_keeps_file_reads_diffs_and_unknown_commands_verbatim():
    for command in ("cat setup.py", "head -50 a.py", "sed -n 1,20p a.py", "git diff", "echo hi"):
        assert rtk.pre_tool_use(_bash(command)) is None


def test_shows_the_next_test_run_in_full_after_a_failure():
    assert rtk.pre_tool_use(_bash("pytest -x")) is not None
    rtk.post_tool_use({**_bash("pytest -x"), "tool_response": {"stdout": "1 failed, 3 passed"}})
    assert rtk.pre_tool_use(_bash("pytest -x")) is None
    rtk.post_tool_use({**_bash("pytest -x"), "tool_response": {"stdout": "4 passed"}})
    assert rtk.pre_tool_use(_bash("pytest -x")) is not None


def test_stays_off_when_saver_mode_is_off_rtk_is_missing_or_rtk_has_its_own_hook(
    tmp_path, monkeypatch
):
    settings.save_config({"saver": False})
    assert rtk.pre_tool_use(_bash("git status")) is None
    settings.save_config({"saver": True})
    monkeypatch.setenv("TOKENOPS_RTK", "")
    monkeypatch.setenv("PATH", "")
    assert rtk.pre_tool_use(_bash("git status")) is None
    assert rtk.status().startswith("off (rtk not found")
    monkeypatch.setenv("TOKENOPS_RTK", f'"{sys.executable}" "{FAKE}"')
    hooks = tmp_path / "claude" / "settings.json"
    hooks.parent.mkdir(parents=True, exist_ok=True)
    hooks.write_text('{"hooks": {"PreToolUse": [{"command": "rtk hook claude"}]}}')
    assert rtk.status().startswith("off (RTK's own hook")
    assert rtk.pre_tool_use(_bash("git status")) is None


def _big_bash(stdout, **response):
    return {**_bash("git log --stat -n 200"), "tool_response": {"stdout": stdout, **response}}


def _saved_tokens():
    from tokenops_core import governor

    return governor.saved()["tokens"]


def test_trims_a_large_bash_result_that_claude_code_shows_inline():
    settings.save_config({"saver": True, "savers": {"trim": "on"}})
    out = rtk.post_tool_use(_big_bash("commit line\n" * 2_400))  # 28,800 chars, under 30,000
    trimmed = out["hookSpecificOutput"]["updatedToolOutput"]["stdout"]
    assert "TokenOps trimmed this output" in trimmed
    assert _saved_tokens() > 0


@pytest.mark.parametrize(
    "response",
    [
        # Claude Code saved a 217 KB log to a file and kept a 30,000-char copy for the hook.
        {"persistedOutputPath": "/tmp/tool-results/b1.txt", "persistedOutputSize": 217_000},
        {},  # the same copy without the persisted fields: its size alone says so
    ],
)
def test_counts_no_saving_on_output_claude_code_saved_to_a_file(response):
    settings.save_config({"saver": True, "savers": {"trim": "on"}})
    stdout = ("x" * 99 + "\n") * 300  # 30,000 chars: Claude Code's inline limit
    assert rtk.post_tool_use(_big_bash(stdout, **response)) is None
    assert _saved_tokens() == 0


def test_a_file_saved_result_over_two_hundred_kb_is_left_alone():
    settings.save_config({"saver": True, "savers": {"trim": "on"}})
    stdout = "y" * 217_000
    payload = _big_bash(stdout, persistedOutputPath="/tmp/r.txt", persistedOutputSize=217_000)
    assert rtk.post_tool_use(payload) is None
    assert _saved_tokens() == 0


def test_follows_the_users_inline_limit(tmp_path):
    settings.save_config({"saver": True, "savers": {"trim": "on"}})
    claude = tmp_path / "claude"
    claude.mkdir(exist_ok=True)
    (claude / "settings.json").write_text('{"bashOutputMaxChars": 100000}', encoding="utf-8")
    assert rtk.inline_chars() == 100_000
    out = rtk.post_tool_use(_big_bash("commit line\n" * 5_000))  # 60,000 chars, now inline
    assert "updatedToolOutput" in out["hookSpecificOutput"]
    (claude / "settings.json").write_text('{"bashOutputMaxChars": 1}', encoding="utf-8")
    assert rtk.inline_chars() == 4_000  # Claude Code clamps it
