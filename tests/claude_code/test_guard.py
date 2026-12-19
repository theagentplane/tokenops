"""Claude Code plugin: saver mode switch and the resume guard."""

from __future__ import annotations

import json
import pathlib
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
PLUGIN = ROOT / "integrations" / "claude-code" / "scripts"
sys.path.insert(0, str(PLUGIN))

from tokenops_cc import guard, settings  # noqa: E402


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("TOKENOPS_DATA", str(tmp_path / "data"))
    settings.save_config({"saver": True})


def _transcript(tmp_path, ts="2026-11-26T10:00:00Z", context=200_000, five_min=False):
    write = {"ephemeral_5m_input_tokens": 1000} if five_min else {"ephemeral_1h_input_tokens": 1000}
    line = {
        "type": "assistant",
        "timestamp": ts,
        "message": {
            "id": "m1",
            "model": "claude-opus-5-5",
            "usage": {
                "input_tokens": 10,
                "cache_read_input_tokens": context - 1010,
                "cache_creation_input_tokens": 1000,
                "cache_creation": write,
            },
        },
    }
    path = tmp_path / "s.jsonl"
    path.write_text(json.dumps(line) + "\n", encoding="utf-8")
    return {"session_id": "s1", "transcript_path": str(path), "prompt": "hi"}


T0 = 1795687200.0  # 2026-11-26T10:00:00Z


def test_holds_the_first_message_after_the_cache_expired_then_lets_it_through(tmp_path):
    payload = _transcript(tmp_path)
    out = guard.check(payload, now=T0 + 2 * 3600)
    assert out["decision"] == "block"
    assert "$1.60" in out["reason"]  # 200k tokens x $4/M x 2 (1-hour cache write)
    assert guard.check(payload, now=T0 + 2 * 3600 + 30) is None  # sent again: allowed


def test_lets_messages_through_while_the_cache_is_warm_or_the_context_is_small(tmp_path):
    assert guard.check(_transcript(tmp_path), now=T0 + 30 * 60) is None
    assert guard.check(_transcript(tmp_path, context=20_000), now=T0 + 5 * 3600) is None


def test_five_minute_cache_expires_after_five_minutes(tmp_path):
    out = guard.check(_transcript(tmp_path, five_min=True), now=T0 + 10 * 60)
    assert out and "10 min" in out["reason"]


def test_does_nothing_when_saver_mode_is_off(tmp_path):
    settings.save_config({"saver": False})
    assert guard.check(_transcript(tmp_path), now=T0 + 5 * 3600) is None


@pytest.mark.parametrize(
    "var, value",
    [
        ("CLAUDE_CODE_REMOTE", "true"),  # a cloud session
        ("CLAUDE_CODE_ENTRYPOINT", "sdk-cli"),  # claude -p
        ("CLAUDE_CODE_ENTRYPOINT", "sdk-ts"),  # the Agent SDK
        ("CLAUDE_CODE_ENTRYPOINT", "remote_projects"),
        ("TOKENOPS_AUTOMATED", "1"),  # a scheduler says so
    ],
)
def test_never_holds_a_message_no_person_typed(tmp_path, monkeypatch, var, value):
    monkeypatch.setenv(var, value)
    assert guard.check(_transcript(tmp_path), now=T0 + 3 * 3600) is None
    # Nothing was marked as warned: a person typing later in this session is still warned once.
    monkeypatch.delenv(var)
    if var == "CLAUDE_CODE_ENTRYPOINT":
        monkeypatch.setenv(var, "cli")
    assert guard.check(_transcript(tmp_path), now=T0 + 3 * 3600)["decision"] == "block"


@pytest.mark.parametrize(
    "prompt",
    [
        "<task-notification>\n<task-id>b1</task-id> completed</task-notification>",
        '<wake reason="spawn">\n  <message>run the brief</message>\n</wake>',
        "<system-reminder>x</system-reminder>\n<teammate-message>done</teammate-message>",
    ],
)
def test_never_holds_a_turn_a_program_wrote(tmp_path, prompt):
    payload = {**_transcript(tmp_path), "prompt": prompt}
    assert guard.check(payload, now=T0 + 3 * 3600) is None


@pytest.mark.parametrize(
    "prompt",
    [
        "go on <b>now</b>",
        "/deploy staging",
        "<system-reminder>x</system-reminder> carry on",
        '<pasted_content id="1">\nlog\n</pasted_content id="1">',
    ],
)
def test_holds_what_a_person_typed_even_with_tags(tmp_path, prompt):
    payload = {**_transcript(tmp_path), "prompt": prompt}
    assert guard.check(payload, now=T0 + 3 * 3600)["decision"] == "block"


def test_remote_control_holds_typed_messages_but_not_briefs(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_CODE_BRIDGE_SESSION_ID", "session_01abc")
    payload = _transcript(tmp_path)
    brief = '<relay from="coordinator">\n  <note>run it</note>\n</relay>'
    assert guard.check({**payload, "prompt": brief}, now=T0 + 3 * 3600) is None
    typed = guard.check({**payload, "prompt": "carry on"}, now=T0 + 3 * 3600)
    assert typed["decision"] == "block"


@pytest.mark.parametrize("entrypoint", ["cli", "claude-vscode", "claude-desktop"])
def test_still_holds_what_a_person_types(tmp_path, monkeypatch, entrypoint):
    monkeypatch.setenv("CLAUDE_CODE_ENTRYPOINT", entrypoint)
    monkeypatch.setenv("TOKENOPS_AUTOMATED", "0")
    assert guard.check(_transcript(tmp_path), now=T0 + 3 * 3600)["decision"] == "block"


def test_hook_fails_open_on_bad_input():
    r = subprocess.run(
        [sys.executable, str(PLUGIN / "tokenops_hook.py"), "UserPromptSubmit"],
        input="not json",
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert (r.returncode, r.stdout) == (0, "")


def test_reads_timestamps_with_any_number_of_fraction_digits(tmp_path):
    # Python 3.10's fromisoformat reads only 3 or 6 fraction digits; the guard must not go quiet.
    for ts in (
        "2026-11-26T10:00:00.5Z",
        "2026-11-26T10:00:00.1234Z",
        "2026-11-26T10:00:00.123456789Z",
    ):
        out = guard.check(_transcript(tmp_path, ts=ts), now=T0 + 2 * 3600)
        assert out and out["decision"] == "block", ts
