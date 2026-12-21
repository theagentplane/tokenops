"""Shared doctor core: the checks across calls (sessions, overhead, round trips, compaction, TTL)."""

from __future__ import annotations

import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "integrations" / "core"))

from tokenops_core import calls, checks, doctor, surface  # noqa: E402

MODEL = "claude-opus-5-5"
FIXED = 90_000


@pytest.fixture(autouse=True)
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("TOKENOPS_DATA", str(tmp_path))
    yield
    surface.use(surface.CLAUDE_CODE)


def _usage(read: int, write: int, out: int = 200, ttl: str = "1h") -> dict:
    five, hour = (0, write) if ttl == "1h" else (write, 0)
    return {
        "input_tokens": 5,
        "output_tokens": out,
        "cache_read_input_tokens": read,
        "cache_creation_input_tokens": write,
        "cache_creation": {"ephemeral_5m_input_tokens": five, "ephemeral_1h_input_tokens": hour},
    }


def _session(
    name: str, n: int, gap: float = 10, step: int = 600, compact_at: int = 0, ttl: str = "1h"
) -> list[calls.Prompt]:
    """One prompt that led to ``n`` small tool steps on a growing context."""
    p = calls.Prompt(1_000.0, f"work in {name}", "proj", f"/logs/{name}.jsonl")
    ctx, t = FIXED, 1_000.0
    for i in range(n):
        t += gap
        if compact_at and ctx > compact_at:
            ctx = int(compact_at * 0.6)
            usage = _usage(0, ctx, ttl=ttl)
        else:
            usage = _usage(0, ctx, ttl=ttl) if i == 0 else _usage(ctx, step, ttl=ttl)
        p.calls.append(calls.new_call(t, MODEL, usage, gap if i else None))
        ctx += step
    return [p]


def _diag(prompts: list[calls.Prompt], **kw) -> doctor.Diagnosis:
    worst, ranked = calls.rank(prompts, 0)
    return doctor.build(7, worst, ranked, **kw)


def test_sessions_are_ranked_and_one_can_be_picked():
    prompts = _session("aaaa-1111", 50) + _session("bbbb-2222", 5)
    rows = checks.by_session(prompts)
    assert [r.short for r in rows] == ["aaaa-1111"[-8:], "bbbb-2222"[-8:]]
    assert rows[0].calls == 50 and rows[0].peak >= FIXED
    assert checks.pick(prompts, "bbbb") == prompts[1:]  # by the start of the id ...
    assert checks.pick(prompts, "b-2222") == prompts[1:]  # ... or its end
    assert checks.pick(prompts, "nope") == []
    prompts[1].calls[-1].ts = 1e9
    assert checks.pick(prompts, "last") == prompts[1:]


def test_fixed_overhead_is_the_smallest_context_on_every_call():
    prompts = _session("s", 100)
    usd, tokens = checks.overhead(prompts)
    assert tokens == FIXED + 5  # plus the uncached input of the smallest call
    share = usd / sum(c.cost for c in prompts[0].calls)
    assert 0.3 < share < 0.9  # most input is the fixed part early on, less as context grows


def test_round_trips_are_small_steps_on_a_big_context():
    n, usd, ctx = checks.round_trips(_session("s", 30))
    assert n == 29  # all but the first call, which wrote the whole context
    assert ctx > checks.ROUND_TRIP_CTX and usd > 0
    big_steps = _session("t", 30, step=5_000)
    assert checks.round_trips(big_steps)[0] == 0


def test_compaction_that_keeps_a_large_context_is_flagged():
    prompts = _session("s", 400, compact_at=200_000)
    found = checks.compactions(prompts)
    assert found and found[0].before > 200_000 and found[0].after == 120_005
    d = _diag(prompts)
    text = doctor.render(d)
    assert "already compact" in text and "/clear" in text
    calls.rank(prompts, 0)
    assert prompts[0].cause == "HUGE CONTEXT"
    assert "already compacted" in prompts[0].detail[1] and "/clear" in prompts[0].better


def test_a_one_hour_cache_with_no_pauses_costs_more_than_it_saves():
    prompts = _session("s", 200, step=8_000)
    life = checks.cache_lifetime(prompts)
    assert life.premium_1h > 0 and life.saved_1h == 0
    assert '"promptCacheTtl": "5m"' in doctor.render(_diag(prompts))


def test_a_one_hour_cache_that_bridges_pauses_is_kept():
    prompts = _session("s", 40, gap=20 * 60)
    life = checks.cache_lifetime(prompts)
    assert life.saved_1h > life.premium_1h
    assert "promptCacheTtl" not in doctor.render(_diag(prompts))


def test_five_minute_rewrites_after_short_pauses_suggest_an_hour():
    prompts = _session("s", 40, gap=20 * 60, ttl="5m")
    for c in prompts[0].calls[1:]:  # each pause re-wrote the conversation
        c.usage = _usage(0, c.ctx, ttl="5m")
        c.cost = calls.new_call(c.ts, MODEL, c.usage, c.gap).cost
        c.expired = True
        c.ttl = 300
    life = checks.cache_lifetime(prompts)
    assert life.rewrites_5m > life.premium_5m_to_1h
    assert '"promptCacheTtl": "1h"' in doctor.render(_diag(prompts))


def test_report_shows_sessions_and_focus_narrows_to_one():
    prompts = _session("aaaa-1111", 50) + _session("bbbb-2222", 5)
    d = _diag(prompts, tool_calls={"Bash": 40, "Read": 9})
    text = doctor.render(d)
    assert "Your most expensive sessions" in text
    assert "--session aaaa-1111"[-8:] in text
    one = doctor.focus(d, "bbbb")
    assert one and one.sessions == 1 and one.focus and one.focus.short == "bbbb-2222"[-8:]
    assert "session " + one.focus.short in doctor.render(one)
    assert "most expensive sessions" not in doctor.render(one)
    assert "Share yours" not in doctor.render(one)  # its numbers are for the whole period
    assert doctor.focus(d, "zzzz") is None


def test_rereads_are_reported_when_the_surface_counts_them():
    prompts = _session("s", 50)
    quiet = doctor.render(_diag(prompts, tool_chars=1_000_000))
    assert "re-read a file" not in quiet
    d = _diag(prompts, tool_chars=1_000_000, rereads=(12, 200_000))
    assert "12 file reads re-read a file" in doctor.render(d)


def test_amounts_under_a_cent_keep_their_digits():
    assert (
        calls.usd(0.0042) == "$0.0042" and calls.usd(12.5) == "$12.50" and calls.usd(0) == "$0.00"
    )


@pytest.mark.parametrize(("n", "loop"), [(1, False), (2, False), (6, True)])
def test_a_few_calls_that_mostly_re_read_are_not_a_long_loop(n, loop):
    p = calls.Prompt(1_000.0, "hello", "proj", "/logs/s.jsonl")
    p.calls = [
        calls.new_call(1_001.0 + i, MODEL, _usage(90_000, 0, out=50), None) for i in range(n)
    ]
    calls.rank([p], 0)
    assert (p.cause == "LONG LOOP") is loop


def test_provider_cache_lifetimes():
    """Documented provider defaults (checked 2026-12-21); unknown models fall back to the surface."""
    from tokenops_core import lifetime, surface

    assert lifetime.provider_ttl("claude-sonnet-5-5") == 300
    assert lifetime.provider_ttl("gpt-5.6-luna") == 1800
    assert lifetime.provider_ttl("gpt-6-sol") == 1800
    assert lifetime.provider_ttl("gpt-6.2-astra") == 1800
    assert lifetime.provider_ttl("gpt-5.5") == 600
    assert lifetime.provider_ttl("gpt-5-mini") == 600
    assert lifetime.provider_ttl("o4-mini") == 600
    assert lifetime.provider_ttl("gemini-3.8-flash") is None
    assert lifetime.provider_ttl("mai-code-2-flash") is None
    assert lifetime.ttl_for("mai-code-2-flash") == surface.current().ttl
    assert lifetime.ttl_for("gpt-6-sol", logged=3600) == 3600
