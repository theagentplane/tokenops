"""Model prices (USD per million tokens) and the cost of one response's usage.

Rates come from ``prices.json``, generated from ``tokenops.framework.pricing`` by
``scripts/sync-agent-plugins.py`` (one price source, ADR 0009). When the user has refreshed
prices (``pricebook.refresh``, opt-in), the refreshed rows in the plugin's data folder are laid
over the bundled ones. Cache writes are priced as a multiple of the input rate; fast mode bills
2x. Unknown models are priced at the surface's default model and flagged, so a report never
silently shows $0.

Where an agent's log records what each call was billed (Copilot's AI credits), its reader passes
the rates it found to ``bill`` and puts the call's billed dollars in the usage block as
``billed_usd``: those win over the price book for that model and that call.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from . import surface

_DATA = json.loads((Path(__file__).with_name("prices.json")).read_text(encoding="utf-8"))
BUNDLED: dict[str, dict[str, float]] = _DATA["models"]
PRICES: dict[str, dict[str, float]] = dict(BUNDLED)
BUNDLED_AS_OF: str = _DATA.get("as_of", "")
CACHE_WRITE_5M: float = _DATA["cache_write_5m"]
CACHE_WRITE_1H: float = _DATA["cache_write_1h"]
FAST_MULTIPLIER = 2.0
DEFAULT_MODEL = "claude-opus-5-5"
VERSION = re.compile(r"-\d{1,2}(-|$)")  # what follows a model's name in a newer version's
_loaded_from: list[str] = [""]
#: Rates an agent's log billed a model at (``bill``); they win over ``PRICES``.
BILLED: dict[str, dict[str, float]] = {}


def _load_refreshed() -> None:
    """Lay prices the user refreshed over the bundled ones (again if the data folder changed)."""
    from . import pricebook, settings  # late: they need the surface set first

    where = settings.data_key()
    if _loaded_from[0] == where:
        return
    _loaded_from[0] = where
    PRICES.clear()
    PRICES.update(BUNDLED)
    PRICES.update(pricebook.refreshed_models())


def reload() -> None:
    """Read refreshed prices again (after a refresh)."""
    _loaded_from[0] = ""


def bill(model: str, row: dict[str, float]) -> None:
    """Price ``model`` at the rates its agent billed (``input``, ``output``, ``cache_read``)."""
    BILLED[(model or "").strip()] = row


def price_for(model: str) -> tuple[dict[str, float], bool]:
    """(price row, known). Accepts suffixed ids such as ``claude-haiku-4-5-20251001``, but not a
    newer version: ``claude-opus-5-7`` is not ``claude-opus-5``."""
    _load_refreshed()
    m = (model or "").strip()
    if m in BILLED:
        return BILLED[m], True
    for key in sorted(PRICES, key=len, reverse=True):
        if m == key or (m.startswith(key + "-") and not VERSION.match(m[len(key) :])):
            return PRICES[key], True
    default = surface.current().default_model
    return PRICES.get(default, PRICES[DEFAULT_MODEL]), False


def write_tokens(usage: dict) -> tuple[int, int]:
    """(5-minute, 1-hour) cache-write tokens; untyped writes count as 5-minute."""
    cc = usage.get("cache_creation") or {}
    w1h = cc.get("ephemeral_1h_input_tokens") or 0
    w5m = cc.get("ephemeral_5m_input_tokens")
    if w5m is None:
        w5m = max(0, (usage.get("cache_creation_input_tokens") or 0) - w1h)
    return w5m, w1h


def usage_cost(model: str, usage: dict, speed: str | None = None) -> tuple[float, bool]:
    """Cost in USD of one response's usage block, and whether the model's price was known.

    A block with ``billed_usd`` costs what the agent billed for it.
    """
    p, known = price_for(model)
    if usage.get("billed_usd") is not None:
        return float(usage["billed_usd"]), True
    w5m, w1h = write_tokens(usage)
    cost = (
        (usage.get("input_tokens") or 0) * p["input"]
        + (usage.get("output_tokens") or 0) * p["output"]
        + (usage.get("cache_read_input_tokens") or 0) * p["cache_read"]
        + (w5m * CACHE_WRITE_5M + w1h * CACHE_WRITE_1H) * p["input"]
    ) / 1e6
    return cost * (FAST_MULTIPLIER if speed == "fast" else 1.0), known
