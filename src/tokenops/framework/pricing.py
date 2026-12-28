"""Pricing — the production price book (Instrument's price half).

Promotes the tests' ``toy_price`` to a real, per-model rate table. Rates are
**approximate** (rough public list prices) and easy to swap; what matters for the control
plane is that every live ``Governor`` has a ``PriceFn`` that:

  * prices in **micro-USD integers** (``$1.00 == 1_000_000``), so no float drift;
  * accounts for the hidden categories (``cached`` cheaper input, ``reasoning`` like output);
  * **fails closed** on an unknown model (raises) — it never silently returns 0.

Rates are stored as **micros per 1,000,000 tokens** (so ``$0.15 / 1M tokens`` = ``150_000``).
"""

from __future__ import annotations

from dataclasses import dataclass

from tokenops.framework.core import Micros, Usage
from tokenops.framework.ledger import PriceFn

_PER_MILLION = 1_000_000


@dataclass(frozen=True)
class Rate:
    """micros per 1,000,000 tokens. ``cached`` defaults to half the input rate; ``reasoning``
    defaults to the output rate."""

    input: int
    output: int
    cached: int | None = None
    reasoning: int | None = None


#: Anthropic charges prompt-cache writes as a multiple of the input rate: 1.25x for the
#: 5-minute cache, 2x for the 1-hour cache. ``Usage`` has no cache-write bucket yet, so the
#: governor does not apply these; readers of raw transcripts (the Claude Code plugin) do.
CACHE_WRITE_5M = 1.25
CACHE_WRITE_1H = 2.0

#: The day ``DEFAULT_RATES`` was last checked against the providers' list prices. The coding-agent
#: plugins show how old their prices are from this date.
PRICES_AS_OF = "2026-12-17"

#: List prices (micros per 1M tokens). Claude rates are Anthropic's first-party list prices from
#: https://platform.claude.com/docs/en/about-claude/pricing (read 2026-11-26); ``cached`` is the
#: cache-read rate. Haiku 5.5 prompts over 100K tokens cost 5x and are not modelled. The
#: gpt-4o rows are approximate. The OpenAI (Codex) and Gemini (Gemini CLI, Antigravity) rows are a
#: one-time pull of list prices from LiteLLM's ``model_prices_and_context_window.json`` (read
#: 2026-12-17), checked against OpenRouter's ``/api/v1/models``; Claude rows matched both.
#: Gemini's implicit cache has no write premium; OpenAI bills cache writes at 1.25x input, like
#: Anthropic's 5-minute cache. Gemini prompts over 200K tokens cost more and are not modelled.
#: The Grok and Composer rows (Cursor, sold as Grok Build) are a one-time pull (2026-12-19) of the
#: Grok Build models page, https://docs.grok.com/build/agents-window/models-and-pricing (updated
#: 2026-11-23), whose Grok 4.6/4.7 rates match xAI's API list prices; grok-4.5's cache read and
#: grok-4.3/4.20 are xAI's (via LiteLLM). ``-fast`` rows are Cursor's fast mode, which is not
#: always 2x (Grok 4.5 fast output is 3x). ``-500k`` is Grok 4.7 past 256K input tokens. Composer 2
#: is from Cursor's launch post; its cache-read rates are not on Cursor's pages (from a May 2026
#: write-up). Neither xAI nor Cursor charges for cache writes.
DEFAULT_RATES: dict[str, Rate] = {
    "gpt-4o-mini": Rate(input=150_000, output=600_000),
    "gpt-4o": Rate(input=2_500_000, output=10_000_000),
    "gpt-6-luna": Rate(input=100_000, output=500_000, cached=10_000),
    "gpt-6-sol": Rate(input=2_000_000, output=10_000_000, cached=200_000),
    "gpt-6-astra": Rate(input=10_000_000, output=50_000_000, cached=1_000_000),
    "gpt-6.1-sol": Rate(input=2_000_000, output=10_000_000, cached=100_000),
    "gpt-6.1-terra": Rate(input=1_000_000, output=5_000_000, cached=50_000),
    "gpt-6.2-sol": Rate(input=2_000_000, output=10_000_000, cached=100_000),
    "gpt-6.2-astra": Rate(input=8_000_000, output=40_000_000, cached=400_000),
    "gpt-6.3-astra": Rate(input=8_000_000, output=40_000_000, cached=400_000),
    "gpt-5.6": Rate(input=5_000_000, output=30_000_000, cached=500_000),
    "gpt-5.6-sol": Rate(input=5_000_000, output=30_000_000, cached=500_000),
    "gpt-5.6-terra": Rate(input=2_000_000, output=12_000_000, cached=200_000),
    "gpt-5.6-luna": Rate(input=200_000, output=1_200_000, cached=20_000),
    "gpt-5.5": Rate(input=5_000_000, output=30_000_000, cached=500_000),
    "gpt-5.3-codex": Rate(input=1_750_000, output=14_000_000, cached=175_000),
    "gpt-5.2-codex": Rate(input=1_750_000, output=14_000_000, cached=175_000),
    "gpt-5.1-codex-max": Rate(input=1_250_000, output=10_000_000, cached=125_000),
    "gpt-5.1-codex-mini": Rate(input=250_000, output=2_000_000, cached=25_000),
    "gemini-4-argon": Rate(input=4_000_000, output=20_000_000, cached=200_000),
    "gemini-4-carbon": Rate(input=4_000_000, output=20_000_000, cached=200_000),
    "gemini-4-neon": Rate(input=3_000_000, output=15_000_000, cached=150_000),
    "gemini-4-hydrogen": Rate(input=1_500_000, output=7_500_000, cached=75_000),
    "gemini-3.8-flash": Rate(input=750_000, output=3_750_000, cached=75_000),
    "gemini-3.7-flash": Rate(input=750_000, output=3_750_000, cached=75_000),
    "gemini-3.6-flash": Rate(input=750_000, output=3_750_000, cached=75_000),
    "gemini-3.5-flash": Rate(input=1_500_000, output=9_000_000, cached=150_000),
    "gemini-3.5-flash-lite": Rate(input=300_000, output=2_500_000, cached=30_000),
    "gemini-3.1-pro-preview": Rate(input=2_000_000, output=12_000_000, cached=200_000),
    "gemini-3.1-flash-lite": Rate(input=250_000, output=1_500_000, cached=25_000),
    "composer-2.5": Rate(input=500_000, output=2_500_000, cached=200_000),
    "composer-2.5-fast": Rate(input=3_000_000, output=15_000_000, cached=500_000),
    "composer-2": Rate(input=500_000, output=2_500_000, cached=200_000),
    "composer-2-fast": Rate(input=1_500_000, output=7_500_000, cached=350_000),
    "grok-4.7": Rate(input=2_000_000, output=6_000_000, cached=500_000),
    "grok-4.7-fast": Rate(input=4_000_000, output=12_000_000, cached=1_000_000),
    "grok-4.7-500k": Rate(input=4_000_000, output=12_000_000, cached=1_000_000),
    "grok-4.7-500k-fast": Rate(input=6_000_000, output=18_000_000, cached=1_500_000),
    "grok-4.6": Rate(input=2_000_000, output=6_000_000, cached=500_000),
    "grok-4.6-fast": Rate(input=4_000_000, output=12_000_000, cached=1_000_000),
    "grok-4.5": Rate(input=2_000_000, output=6_000_000, cached=300_000),
    "grok-4.5-fast": Rate(input=4_000_000, output=18_000_000, cached=1_000_000),
    "grok-4.3": Rate(input=1_250_000, output=2_500_000, cached=200_000),
    "grok-4.20": Rate(input=1_250_000, output=2_500_000, cached=200_000),
    "claude-fable-5-2": Rate(input=8_000_000, output=40_000_000, cached=200_000),
    "claude-mythos-5-2": Rate(input=8_000_000, output=40_000_000, cached=200_000),
    "claude-fable-5-1": Rate(input=10_000_000, output=50_000_000, cached=250_000),
    "claude-mythos-5-1": Rate(input=10_000_000, output=50_000_000, cached=250_000),
    "claude-fable-5": Rate(input=10_000_000, output=50_000_000, cached=1_000_000),
    "claude-mythos-5": Rate(input=10_000_000, output=50_000_000, cached=1_000_000),
    "claude-opus-5-6": Rate(input=4_000_000, output=20_000_000, cached=200_000),
    "claude-opus-5-5": Rate(input=4_000_000, output=20_000_000, cached=200_000),
    "claude-opus-5": Rate(input=5_000_000, output=25_000_000, cached=500_000),
    "claude-opus-4-8": Rate(input=5_000_000, output=25_000_000, cached=500_000),
    "claude-opus-4-7": Rate(input=5_000_000, output=25_000_000, cached=500_000),
    "claude-opus-4-6": Rate(input=5_000_000, output=25_000_000, cached=500_000),
    "claude-opus-4-5": Rate(input=5_000_000, output=25_000_000, cached=500_000),
    "claude-sonnet-5-6": Rate(input=2_000_000, output=10_000_000, cached=100_000),
    "claude-sonnet-5-5": Rate(input=2_000_000, output=10_000_000, cached=100_000),
    "claude-sonnet-5": Rate(input=2_000_000, output=10_000_000, cached=200_000),
    "claude-sonnet-4-6": Rate(input=3_000_000, output=15_000_000, cached=300_000),
    "claude-sonnet-4-5": Rate(input=3_000_000, output=15_000_000, cached=300_000),
    "claude-haiku-5-5": Rate(input=100_000, output=500_000, cached=10_000),
    "claude-haiku-4-5": Rate(input=1_000_000, output=5_000_000, cached=100_000),
}


def build_price_book(rates: dict[str, Rate] | None = None) -> PriceFn:
    """Return a ``PriceFn`` ``(provider, model, usage) -> micros`` over a rate table.

    Fail closed: an unknown model raises ``ValueError`` rather than returning 0.
    """
    table = dict(DEFAULT_RATES if rates is None else rates)

    def price(provider: str, model: str, usage: object) -> Micros:
        if not isinstance(usage, Usage):
            raise TypeError(f"expected Usage, got {type(usage)!r}")
        rate = table.get(model)
        if rate is None:
            raise ValueError(
                f"no price for model {model!r} (provider {provider!r}); failing closed"
            )
        cached_rate = rate.cached if rate.cached is not None else rate.input // 2
        reasoning_rate = rate.reasoning if rate.reasoning is not None else rate.output
        total = (
            usage.input * rate.input
            + usage.output * rate.output
            + usage.cached * cached_rate
            + usage.reasoning * reasoning_rate
        )
        return total // _PER_MILLION

    return price
