"""Claude Code plugin: the doctor groups calls under prompts and names the costliest ones."""

from __future__ import annotations

import json
import pathlib
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "integrations" / "claude-code" / "scripts"))

from tokenops_cc.doctor import diagnose, render  # noqa: E402
from tokenops_cc.prompts import find, prompt_lines  # noqa: E402

NOW = time.time()


def _ts(hours_ago: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(NOW - hours_ago * 3600))


def _user(text: str, cwd: str = "/home/me/shop-api") -> dict:
    return {"type": "user", "cwd": cwd, "message": {"role": "user", "content": text}}


def _assistant(mid: str, hours_ago: float, read: int = 50_000, w1h: int = 0, out: int = 200):
    usage = {
        "input_tokens": 10,
        "output_tokens": out,
        "cache_read_input_tokens": read,
        "cache_creation_input_tokens": w1h,
        "cache_creation": {"ephemeral_5m_input_tokens": 0, "ephemeral_1h_input_tokens": w1h},
    }
    return {
        "type": "assistant",
        "timestamp": _ts(hours_ago),
        "message": {"id": mid, "model": "claude-opus-5-5", "usage": usage},
    }


def _session(path: pathlib.Path, lines: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(x) + "\n" for x in lines), encoding="utf-8")


def _break_session() -> list[dict]:
    return [
        _user("set up the project"),
        _assistant("m1", 10),
        _assistant("m2", 9.9),
        _user("fix the login test with key a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6"),
        _assistant("m3", 7, read=0, w1h=400_000),  # back after ~3 h: whole context re-bought
        _assistant("m4", 6.9),
    ]


def test_names_the_prompt_project_and_the_expired_cache(tmp_path):
    _session(tmp_path / "p" / "s.jsonl", _break_session())
    worst, prompts = find(str(tmp_path), days=7, top=2)
    assert [len(p.calls) for p in prompts] == [2, 2]  # calls are grouped under their prompt
    top = worst[0]
    assert top.cause == "CACHE EXPIRED"
    assert top.text.startswith("fix the login test")
    assert 0 < top.avoidable < top.cost
    text = render(diagnose(str(tmp_path), days=7))
    assert "CACHE EXPIRED" in text and "fix the login test" in text
    assert "shop-api" in text  # the project the prompt was typed in
    assert "400k-token conversation" in text and "2 model calls" in text
    assert "a1b2c3d4" not in text  # long key-like strings are masked
    assert "went to the first message after a break" in text and "x less)" in text


def test_redact_hides_prompts_and_project_names(tmp_path):
    _session(tmp_path / "p" / "s.jsonl", _break_session())
    text = render(diagnose(str(tmp_path), days=7), redact=True, ascii_only=True)
    assert "login" not in text and "(prompt hidden)" in text
    assert "shop-api" not in text and "project A" in text
    text.encode("ascii")


def test_subagent_calls_count_toward_the_prompt_that_started_them(tmp_path):
    lines = [_user("refactor the billing module")] + [
        _assistant(f"m{i}", 5 - i / 100, read=60_000) for i in range(30)
    ]
    _session(tmp_path / "p" / "s.jsonl", lines)
    _session(
        tmp_path / "p" / "s" / "subagents" / "agent-1.jsonl",
        [_assistant(f"a{i}", 4.9 - i / 100, read=60_000) for i in range(5)],
    )
    worst, prompts = find(str(tmp_path), days=7)
    assert len(prompts) == 1 and len(worst[0].calls) == 35
    assert worst[0].cause == "LONG LOOP"
    assert "(5 by subagents)" in "\n".join(prompt_lines(worst))


def test_keeps_prompts_the_app_wraps_in_reminders(tmp_path):
    wrapped = "<system-reminder>\nnote from the app\n</system-reminder>\nwhy is the build red?"
    _session(tmp_path / "p" / "s.jsonl", [_user(wrapped), _assistant("m1", 1)])
    worst, _ = find(str(tmp_path), days=7)
    assert worst[0].text == "why is the build red?"


def test_forked_session_is_counted_once(tmp_path):
    _session(tmp_path / "p" / "parent.jsonl", _break_session())
    _, alone = find(str(tmp_path), days=7)
    fork = _break_session() + [_user("and the signup test"), _assistant("f1", 1)]
    _session(tmp_path / "q" / "fork.jsonl", fork)
    _, both = find(str(tmp_path), days=7)
    assert sum(len(p.calls) for p in both) == sum(len(p.calls) for p in alone) + 1


def test_nothing_to_show(tmp_path):
    assert find(str(tmp_path), days=7) == ([], [])
    assert "No Claude Code usage" in render(diagnose(str(tmp_path), days=7))


def test_share_line_has_the_finding_and_nothing_private(tmp_path):
    from tokenops_cc.doctor import share_line

    _session(tmp_path / "p" / "s.jsonl", _break_session())
    d = diagnose(str(tmp_path), days=7)
    line = share_line(d)
    assert "of my Claude Code usage went to the first message after a break" in line
    assert line.endswith("What's yours? uvx tokenops doctor")
    assert "login" not in line and "shop-api" not in line and "$" not in line
    assert line in render(d, redact=True)


def test_a_turn_another_program_started_is_its_own_prompt(tmp_path):
    """Wakes, relays and scheduled runs carry no typed text but start a turn of their own."""
    wake = '<wake reason="spawn"><message>fix the build</message></wake>'
    reminder = "<system-reminder>only the app's note</system-reminder>"
    lines = [_user(wake), _assistant("m1", 3), _user(reminder), _assistant("m2", 2.9)]
    lines += [_user(wake), _assistant("m3", 1)]
    _session(tmp_path / "p" / "s.jsonl", lines)
    _, prompts = find(str(tmp_path), days=7)
    assert [p.text for p in prompts] == ["(automated: wake)", "(automated: wake)"]
    assert [len(p.calls) for p in prompts] == [2, 1]  # the reminder is not a turn


def test_reads_timestamps_with_any_number_of_fraction_digits(tmp_path):
    # Python 3.10's fromisoformat reads only 3 or 6 fraction digits; such calls must still count.
    lines = _break_session()
    for i, frac in enumerate(("5", "12", "1234", "123456789")):
        line = lines[[1, 2, 4, 5][i]]
        line["timestamp"] = line["timestamp"].replace("Z", f".{frac}Z")
    _session(tmp_path / "p" / "s.jsonl", lines)
    worst, prompts = find(str(tmp_path), days=7, top=2)
    assert [len(p.calls) for p in prompts] == [2, 2]
    assert worst[0].cause == "CACHE EXPIRED"
