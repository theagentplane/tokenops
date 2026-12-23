"""Keep-warm: follows saver mode, pings only a live 1-hour cache, and stops."""

from __future__ import annotations

import datetime as dt
import json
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
    settings.save_config(ON)


def transcript(tmp_path, read=100_000, write=1_000, kind="ephemeral_1h_input_tokens"):
    path = tmp_path / "s.jsonl"
    stamp = dt.datetime.fromtimestamp(T0, dt.timezone.utc).isoformat()
    usage = {
        "cache_read_input_tokens": read,
        "cache_creation_input_tokens": write,
        "cache_creation": {kind: write},
    }
    msg = {"model": "claude-opus-5-5", "usage": usage}
    path.write_text(json.dumps({"type": "assistant", "timestamp": stamp, "message": msg}) + "\n")
    return {"session_id": "s1", "transcript_path": str(path)}


def run(payload, clock=None):
    clock = clock or Clock()
    return keepwarm.wait(payload, "", clock, clock.sleep)


def test_pings_when_switched_on(tmp_path):
    clock = Clock()
    assert keepwarm.MARK in run(transcript(tmp_path), clock)
    assert clock.now == T0 + keepwarm.WAIT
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
    payload = transcript(tmp_path)
    sent = [run(payload) for _ in range(keepwarm.DEFAULT_PINGS + 1)]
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
    assert run(transcript(tmp_path))
    assert run(transcript(tmp_path, read=0, write=100_000)) is None
    assert run(transcript(tmp_path)) is None
    assert "rewrote" in keepwarm.note("s1")


def test_a_real_prompt_cancels_the_waiter(tmp_path):
    clock = Clock()

    def typed(seconds):
        clock.sleep(seconds)
        keepwarm.on_prompt({"session_id": "s1", "prompt": "back"})

    assert keepwarm.wait(transcript(tmp_path), "", clock, typed) is None


def test_only_a_typed_prompt_restarts_the_count(tmp_path):
    payload = transcript(tmp_path)
    path = Path(payload["transcript_path"])

    def add(text, stamp):
        line = {"type": "user", "timestamp": stamp, "message": {"content": text}}
        path.write_text(path.read_text() + json.dumps(line) + "\n")

    add("hello", "2027-01-15T07:00:00Z")
    for _ in range(keepwarm.DEFAULT_PINGS):
        assert run(payload)
    add(keepwarm.MESSAGE, "2027-01-15T07:50:00Z")
    assert run(payload) is None
    add("back again", "2027-01-15T09:00:00Z")
    assert run(payload)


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
