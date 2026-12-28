"""Shared doctor core: price age nudges, the opt-in refresh, and caches without a write price."""

from __future__ import annotations

import pathlib
import sys
import time

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "integrations" / "core"))

from tokenops_core import calls, pricebook, prices, settings, surface  # noqa: E402

DAY = 86400
NO_WRITES = surface.Surface(
    name="Codex", model="Codex", slug="codex", default_model="gpt-6-luna", cache_writes=False
)


@pytest.fixture(autouse=True)
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("TOKENOPS_DATA", str(tmp_path))
    yield
    surface.use(surface.CLAUDE_CODE)


def test_nudge_steps_are_7_then_every_15_days():
    assert [pricebook.step(d) for d in (0, 6, 7, 14, 15, 29, 30, 44, 45, 61)] == [
        0,
        0,
        7,
        7,
        15,
        15,
        30,
        30,
        45,
        60,
    ]


def test_nudges_once_per_step_and_starts_over_after_a_refresh():
    t0 = pricebook.checked_at()
    assert pricebook.before_report(t0 + 3 * DAY) == ""
    assert "8 days old" in pricebook.before_report(t0 + 8 * DAY)
    assert pricebook.before_report(t0 + 9 * DAY) == ""  # same step: said once
    assert "16 days old" in pricebook.before_report(t0 + 16 * DAY)
    settings.write_json(pricebook.FILE, {"fetched_at": t0 + 16 * DAY, "models": {}})
    pricebook.reset_nudges_if_refreshed()
    assert "7 days old" in pricebook.before_report(t0 + 23 * DAY)


def test_refreshed_rows_are_laid_over_the_bundled_ones():
    rows = pricebook._rows(
        {
            "gpt-6-luna": {
                "litellm_provider": "openai",
                "input_cost_per_token": 2e-7,
                "output_cost_per_token": 1e-6,
                "cache_read_input_token_cost": 2e-8,
            },
            "openrouter/gpt-6-luna": {"litellm_provider": "openrouter"},
            "dall-e-3": {"litellm_provider": "openai", "mode": "image_generation"},
        }
    )
    assert rows == {"gpt-6-luna": {"input": 0.2, "output": 1.0, "cache_read": 0.02}}
    settings.write_json(pricebook.FILE, {"fetched_at": time.time(), "models": rows})
    prices.reload()
    assert prices.price_for("gpt-6-luna")[0]["input"] == pytest.approx(0.2)
    assert "refreshed by you" in pricebook.command("status")


def test_refresh_takes_xai_grok_rows_and_names_the_rows_it_left():
    rows = pricebook._rows(
        {
            "xai/grok-4.7": {
                "litellm_provider": "xai",
                "input_cost_per_token": 2e-6,
                "output_cost_per_token": 6e-6,
                "cache_read_input_token_cost": 5e-7,
            },
            "xai/grok-imagine-image": {"litellm_provider": "xai", "mode": "image_generation"},
            "openrouter/x-ai/grok-4.7": {"litellm_provider": "openrouter"},
            "azure_ai/grok-4.7": {
                "litellm_provider": "azure_ai",
                "input_cost_per_token": 9e-6,
                "output_cost_per_token": 9e-6,
            },
        }
    )
    assert rows == {"grok-4.7": {"input": 2.0, "output": 6.0, "cache_read": 0.5}}
    assert pricebook.not_refreshed() == []  # nothing refreshed yet: nothing to call out
    settings.write_json(pricebook.FILE, {"fetched_at": time.time(), "models": rows})
    prices.reload()
    assert prices.price_for("grok-4.7")[0]["input"] == pytest.approx(2.0)
    assert prices.price_for("grok-4.7-fast")[0] == prices.BUNDLED["grok-4.7-fast"]
    left = pricebook.not_refreshed()
    assert "grok-4.7" not in left
    assert {"grok-4.7-fast", "grok-4.7-500k", "composer-2.5"} <= set(left)
    status = pricebook.command("status")
    assert f"still the shipped prices from {prices.BUNDLED_AS_OF}" in status
    assert "composer-2.5-fast" in status


def test_auto_refresh_is_off_unless_asked(monkeypatch):
    called = []
    monkeypatch.setattr(pricebook, "refresh", lambda: called.append(1) or 1)
    pricebook.before_report(pricebook.checked_at() + 3 * DAY)
    assert not called
    pricebook.command("auto on")
    pricebook.before_report(pricebook.checked_at() + 3 * DAY)
    assert called


def test_a_break_without_cache_writes_is_uncached_input():
    surface.use(NO_WRITES)
    warm = {"input_tokens": 2_000, "cache_read_input_tokens": 100_000, "output_tokens": 50}
    cold = {"input_tokens": 102_000, "cache_read_input_tokens": 0, "output_tokens": 50}
    assert not calls.new_call(0, "gpt-6-luna", warm, gap=3600).expired
    assert not calls.new_call(0, "gpt-6-luna", cold, gap=60).expired  # within the cache lifetime
    c = calls.new_call(0, "gpt-6-luna", cold, gap=3600)
    assert c.expired and c.ttl == 1800  # OpenAI's default for GPT-5.6 and later (b15)
    assert calls.new_call(0, "gpt-6-luna", cold, gap=1200).expired is False
    assert calls.new_call(0, "gpt-6-luna", cold, gap=1200, ttl=600).expired  # the log wins
    assert calls.new_call(0, "mai-code-2-flash", cold, gap=600).ttl == NO_WRITES.ttl
    assert calls.rebuy_usd(c) == pytest.approx(102_000 * 0.1 / 1e6)
    p = calls.Prompt(0, "go on", "shop")
    p.calls = [c]
    calls._explain(p)
    assert p.cause == "CACHE EXPIRED" and "uncached, at 10x the cached price" in p.detail[1]
    assert prices.price_for("some-future-model") == (prices.PRICES["gpt-6-luna"], False)


def test_epoch_reads_any_number_of_fraction_digits():
    """Python 3.10's ``fromisoformat`` alone rejects all but 3 or 6, which would drop the call."""
    from tokenops_core.sessions import epoch

    whole = epoch("2026-12-18T10:00:00Z")
    for fraction in ("5", "50", "500", "5000", "500000", "500000000"):
        assert epoch(f"2026-12-18T10:00:00.{fraction}Z") == whole + 0.5
    assert epoch("2026-12-18T15:30:00.5+05:30") == whole + 0.5
    assert epoch("not a time") is None
    assert epoch(None) is None


def test_a_newer_version_does_not_take_an_older_price():
    assert prices.price_for("claude-opus-5-6")[0]["cache_read"] == pytest.approx(0.2)
    assert prices.price_for("claude-haiku-4-5-20251001") == (
        prices.PRICES["claude-haiku-4-5"],
        True,
    )
    assert not prices.price_for("claude-opus-5-99")[1]
    assert not prices.price_for("claude-opus-5-99-20270101")[1]
