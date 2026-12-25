"""Keep-warm: follows saver mode, pings only a live 1-hour cache, and stops."""

from __future__ import annotations

import datetime as dt
import json
import socket
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "integrations" / "claude-code" / "scripts"
sys.path.insert(0, str(SCRIPTS))
from tokenops_cc import keepwarm  # noqa: E402
from tokenops_core import settings  # noqa: E402

T0 = 1_800_000_000.0
INF = float("inf")
ON = {"saver": True, "savers": {"keepwarm": "on"}}
DAY = 86400


class Clock:
    def __init__(self, now=T0):
        self.now = now

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


@pytest.fixture(autouse=True)
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("TOKENOPS_DATA", str(tmp_path / "data"))
    monkeypatch.delenv("CLAUDE_CODE_ENTRYPOINT", raising=False)
    monkeypatch.setattr(keepwarm, "online", lambda: True)
    settings.save_config(ON)


def transcript(tmp_path, read=100_000, write=1_000, kind="ephemeral_1h_input_tokens", at=T0):
    path = tmp_path / "s.jsonl"
    stamp = dt.datetime.fromtimestamp(at, dt.timezone.utc).isoformat()
    usage = {
        "cache_read_input_tokens": read,
        "cache_creation_input_tokens": write,
        "cache_creation": {kind: write},
    }
    msg = {"model": "claude-opus-5-5", "usage": usage}
    line = json.dumps({"type": "assistant", "timestamp": stamp, "message": msg}) + "\n"
    with path.open("a", encoding="utf-8") as f:
        f.write(line)
    return {"session_id": "s1", "transcript_path": str(path)}


def run(payload, clock=None):
    clock = clock or Clock()
    return keepwarm.wait(payload, "", clock, clock.sleep)


def test_pings_when_switched_on(tmp_path):
    clock = Clock()
    assert keepwarm.MARK in run(transcript(tmp_path), clock)
    assert clock.now == T0 + keepwarm.WAIT
    assert "1 pings" not in keepwarm.note("s1")  # not before a reply follows it
    run(transcript(tmp_path, at=clock.now + 1), clock)
    assert "1 pings" in keepwarm.note("s1")


@pytest.mark.parametrize(
    "config", [{"saver": False, "savers": {"keepwarm": "on"}}, {"saver": True}]
)
def test_off_by_default_and_without_saver_mode(tmp_path, config):
    settings.save_config(config)
    assert run(transcript(tmp_path)) is None


def test_switched_off_while_waiting(tmp_path):
    clock = Clock()

    def off(seconds):
        clock.sleep(seconds)
        settings.save_config({"saver": False})

    assert keepwarm.wait(transcript(tmp_path), "", clock, off) is None


def test_stops_at_the_limit(tmp_path):
    clock = Clock()
    sent = [
        run(transcript(tmp_path, at=clock.now), clock) for _ in range(keepwarm.DEFAULT_PINGS + 1)
    ]
    assert all(sent[:-1]) and sent[-1] is None


def test_never_pings_an_expired_cache(tmp_path):
    clock = Clock()
    payload = transcript(tmp_path)
    assert keepwarm.wait(payload, "", clock, lambda _s: clock.sleep(7200)) is None
    assert "expired" in keepwarm.note("s1")


@pytest.mark.parametrize(
    "kwargs", [{"kind": "ephemeral_5m_input_tokens"}, {"read": 1_000}], ids=["5m", "small"]
)
def test_skips(tmp_path, kwargs):
    assert run(transcript(tmp_path, **kwargs)) is None


def test_stops_after_a_ping_that_rewrote(tmp_path):
    clock = Clock()
    assert run(transcript(tmp_path), clock)
    assert run(transcript(tmp_path, read=0, write=100_000, at=clock.now + 1), clock) is None
    assert run(transcript(tmp_path, at=clock.now + 2), clock) is None
    assert "rewrote" in keepwarm.note("s1")


def test_a_real_prompt_cancels_the_waiter(tmp_path):
    clock = Clock()

    def typed(seconds):
        clock.sleep(seconds)
        keepwarm.on_prompt({"session_id": "s1", "prompt": "back"})

    assert keepwarm.wait(transcript(tmp_path), "", clock, typed) is None


def add_prompt(path, text, stamp, **extra):
    line = {"type": "user", "timestamp": stamp, "message": {"content": text}, **extra}
    with Path(path).open("a", encoding="utf-8") as f:
        f.write(json.dumps(line) + "\n")


#: Our ping as Claude Code 2.1.358 delivers it, to the prompt hook and to the transcript.
DELIVERED = (
    "<task-notification>\n<summary>Stop hook feedback</summary>\n</task-notification>\n"
    f'<system-reminder>\nStop hook blocking error from command "Stop": {keepwarm.MESSAGE}\n'
    "</system-reminder>"
)


def test_only_a_typed_prompt_restarts_the_count(tmp_path):
    clock = Clock()
    path = transcript(tmp_path)["transcript_path"]
    add_prompt(path, "hello", "2027-01-15T07:00:00Z")
    for _ in range(keepwarm.DEFAULT_PINGS):
        assert run(transcript(tmp_path, at=clock.now), clock)
        add_prompt(path, DELIVERED, "2027-01-15T07:50:00Z")
    assert run(transcript(tmp_path, at=clock.now), clock) is None
    note = {"origin": {"kind": "task-notification"}}
    add_prompt(path, "a background task ended", "2027-01-15T08:00:00Z", **note)
    assert run(transcript(tmp_path, at=clock.now), clock) is None
    add_prompt(path, "back again", "2027-01-15T09:00:00Z")
    assert run(transcript(tmp_path, at=clock.now), clock)


@pytest.mark.parametrize(
    "prompt", [f"what does '{keepwarm.MARK}' mean?", f"I saw this: {keepwarm.MESSAGE}"]
)
def test_a_prompt_that_quotes_the_ping_is_a_real_prompt(tmp_path, prompt):
    clock = Clock()

    def typed(seconds):
        clock.sleep(seconds)
        keepwarm.on_prompt({"session_id": "s1", "prompt": prompt})

    assert keepwarm.wait(transcript(tmp_path), "", clock, typed) is None
    assert keepwarm._typed({"type": "user", "message": {"content": prompt}})


def test_the_ping_itself_is_not_a_real_prompt(tmp_path):
    assert run(transcript(tmp_path))
    keepwarm.on_prompt({"session_id": "s1", "prompt": DELIVERED})
    assert keepwarm.load("s1")["pinged"]
    assert not keepwarm._typed({"type": "user", "message": {"content": DELIVERED}})


def test_waits_for_a_connection(tmp_path, monkeypatch):
    clock = Clock()
    back = T0 + keepwarm.WAIT + 300
    monkeypatch.setattr(keepwarm, "online", lambda: clock.now >= back)
    assert run(transcript(tmp_path), clock)
    assert back <= clock.now < back + 2 * keepwarm.STEP


def test_offline_until_the_cache_expires(tmp_path, monkeypatch):
    monkeypatch.setattr(keepwarm, "online", lambda: False)
    assert run(transcript(tmp_path)) is None
    assert "no connection" in keepwarm.note("s1") and "pings" not in keepwarm.note("s1")


def fail(payload, clock, error="unknown"):
    return keepwarm.retry({**payload, "error": error}, clock, clock.sleep)


def test_a_failed_ping_is_retried_and_not_counted(tmp_path):
    clock = Clock()
    payload = transcript(tmp_path)
    assert run(payload, clock)
    assert fail(payload, clock)
    assert clock.now == T0 + keepwarm.WAIT + keepwarm.RETRY
    run(transcript(tmp_path, at=clock.now + 1), clock)
    assert keepwarm.load("s1")["total_pings"] == 1
    assert keepwarm.load("s1")["retries"] == 0


def test_gives_up_on_failures(tmp_path):
    clock = Clock()
    payload = transcript(tmp_path)
    assert run(payload, clock)
    assert all(fail(payload, clock) for _ in range(keepwarm.MAX_RETRIES))
    assert fail(payload, clock) is None
    assert "failed (unknown)" in keepwarm.note("s1")


def test_no_retry_when_it_cannot_help(tmp_path):
    clock = Clock()
    payload = transcript(tmp_path)
    assert fail(payload, clock) is None  # the user's own turn failed
    assert run(payload, clock)
    assert fail(payload, clock, "rate_limit") is None
    assert run(payload, Clock())
    late = Clock(T0 + keepwarm.TTL)
    assert fail(payload, late) is None
    assert "expired" in keepwarm.note("s1")


def test_online_asks_the_configured_host(monkeypatch):
    monkeypatch.undo()
    for name in ("HTTPS_PROXY", "https_proxy", "NO_PROXY", "no_proxy", *keepwarm.CLOUDS):
        monkeypatch.delenv(name, raising=False)
    with socket.create_server(("127.0.0.1", 0)) as server, socket.socket() as closed:
        closed.bind(("127.0.0.1", 0))  # taken, but nothing listens
        port, dead = server.getsockname()[1], closed.getsockname()[1]
        monkeypatch.setenv("ANTHROPIC_BASE_URL", f"http://127.0.0.1:{port}")
        assert keepwarm.online()
        monkeypatch.setenv("HTTPS_PROXY", f"http://127.0.0.1:{dead}")
        assert not keepwarm.online()  # Claude Code itself has no direct route
        monkeypatch.setenv("NO_PROXY", "127.0.0.1")
        assert keepwarm.online()
        monkeypatch.delenv("NO_PROXY")
        monkeypatch.delenv("HTTPS_PROXY")
    assert not keepwarm.online()
    monkeypatch.setenv(keepwarm.CLOUDS[0], "1")
    assert keepwarm.online()


def test_session_end_forgets_the_session(tmp_path):
    assert run(transcript(tmp_path))
    keepwarm.on_end({"session_id": "s1"})
    assert keepwarm.load("s1") == {}


def test_ping_count_follows_past_breaks():
    assert keepwarm.best_pings([], 1, 40) == keepwarm.DEFAULT_PINGS
    assert keepwarm.best_pings([INF] * 20, 1, 40) == 0
    assert keepwarm.best_pings([5400.0] * 20, 1, 40) == 1


def test_nudges_once_in_two_weeks_while_off():
    settings.save_config({"saver": True})
    assert "set keepwarm on" in keepwarm.nudge(T0)
    assert keepwarm.nudge(T0 + DAY) == ""
    assert keepwarm.nudge(T0 + 15 * DAY)


def test_no_nudge_right_after_switching_off():
    assert keepwarm.nudge(T0) == ""  # on
    settings.save_config({"saver": True, "savers": {"keepwarm": "off"}})
    assert keepwarm.nudge(T0 + DAY) == ""
    assert keepwarm.nudge(T0 + 15 * DAY)


def test_no_nudge_without_saver_mode():
    settings.save_config({"saver": False})
    assert keepwarm.nudge(T0) == ""
