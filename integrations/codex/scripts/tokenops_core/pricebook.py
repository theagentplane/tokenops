"""How old the prices are, and an opt-in refresh from LiteLLM's public price list.

Prices ship with the plugin (``prices.json``, dated ``as_of``). The plugin makes no network
request unless the user asks: ``tokenops prices refresh`` fetches once, ``tokenops prices auto
on`` lets the doctor refresh when the copy is a day old. Otherwise the doctor nudges when prices
are 7 days old, then at 15, 30, 45 and every 15 days after, once at each step (ADR 0013).

The refreshed rows are saved in the plugin's data folder and laid over the bundled ones.
"""

from __future__ import annotations

import datetime as dt
import json
import time
import urllib.request

from . import settings, surface

SOURCE = (
    "https://raw.githubusercontent.com/BerriAI/litellm/main/model_prices_and_context_window.json"
)
FILE = "prices-refreshed.json"
PROVIDERS = ("anthropic", "openai", "gemini", "vertex_ai-language-models", "xai")
PREFIXES = ("claude-", "gpt-", "o3", "o4", "codex-", "gemini-", "grok-")
#: LiteLLM keys some providers' rows by ``<provider>/<model>``; xAI's carry xAI's own API
#: prices (their ``source`` is api.x.ai/v1/language-models), so we take them, minus the prefix.
STRIP = {"xai": "xai/"}
AUTO_AFTER_S = 86400
FIRST_NUDGE, EVERY = 7, 15


def _rows(data: dict) -> dict[str, dict[str, float]]:
    """LiteLLM entries (USD per token) to our rows (USD per million tokens)."""
    out: dict[str, dict[str, float]] = {}
    for key, v in data.items():
        if not isinstance(v, dict):
            continue
        provider = v.get("litellm_provider")
        name = key.removeprefix(STRIP.get(str(provider), ""))
        if "/" in name or not name.startswith(PREFIXES):
            continue
        if provider not in PROVIDERS or v.get("mode", "chat") != "chat":
            continue
        try:
            inp, outp = float(v["input_cost_per_token"]), float(v["output_cost_per_token"])
        except (KeyError, TypeError, ValueError):
            continue
        read = v.get("cache_read_input_token_cost")
        row = {
            "input": round(inp * 1e6, 6),
            "output": round(outp * 1e6, 6),
            "cache_read": round((float(read) if read is not None else inp / 2) * 1e6, 6),
        }
        if name not in out or provider != "vertex_ai-language-models":
            out[name] = row
    return out


def refresh(timeout: float = 15.0) -> int:
    """Fetch prices now. Returns how many models were priced; raises OSError on failure."""
    req = urllib.request.Request(SOURCE, headers={"User-Agent": "tokenops-doctor"})
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 - fixed https URL
        rows = _rows(json.loads(r.read().decode("utf-8")))
    if not rows:
        raise OSError("the price list had no models we know")
    settings.write_json(FILE, {"fetched_at": time.time(), "source": SOURCE, "models": rows})
    from . import prices

    prices.reload()
    return len(rows)


def refreshed_models() -> dict[str, dict[str, float]]:
    return settings.read_json(FILE).get("models") or {}


def not_refreshed() -> list[str]:
    """Shipped models the last refresh did not cover (e.g. Cursor's fast modes, Composer).

    Their prices stay the plugin's own, dated ``BUNDLED_AS_OF``; a refresh does not update them.
    """
    refreshed = refreshed_models()
    if not refreshed:
        return []
    from .prices import BUNDLED

    return sorted(m for m in BUNDLED if m not in refreshed)


def checked_at() -> float:
    """When the prices in use were last checked: the refresh, else the bundled date."""
    fetched = settings.read_json(FILE).get("fetched_at")
    if fetched:
        return float(fetched)
    from .prices import BUNDLED_AS_OF

    try:
        day = dt.datetime.strptime(BUNDLED_AS_OF, "%Y-%m-%d").replace(tzinfo=dt.timezone.utc)
        return day.timestamp()
    except ValueError:
        return time.time()


def age_days(now: float | None = None) -> int:
    return max(0, int(((now or time.time()) - checked_at()) // 86400))


def step(days: int) -> int:
    """The nudge step reached at this age: 0, then 7, 15, 30, 45, ..."""
    if days < FIRST_NUDGE:
        return 0
    return FIRST_NUDGE if days < EVERY else days // EVERY * EVERY


def before_report(now: float | None = None) -> str:
    """Run before the doctor: refresh if the user opted in, else a nudge line (or "")."""
    config = settings.load_config()
    now = now or time.time()
    if config.get("prices_auto") and now - checked_at() > AUTO_AFTER_S:
        try:
            refresh()
        except (OSError, ValueError):
            return "  Prices: could not refresh now (offline?); using the saved prices."
        return ""
    days = age_days(now)
    reached = step(days)
    if not reached or config.get("prices_nudged_at", 0) >= reached:
        return ""
    config["prices_nudged_at"] = reached
    config["prices_nudged_from"] = checked_at()
    try:
        settings.save_config(config)
    except OSError:  # a read-only sandbox (Codex): nudge again next time
        pass
    cmd = surface.current().prices
    return (
        f"  Prices are {days} days old. Refresh them: {cmd} refresh (or keep fresh: {cmd} auto on)"
    )


def reset_nudges_if_refreshed() -> None:
    config = settings.load_config()
    if config.get("prices_nudged_from") and config["prices_nudged_from"] != checked_at():
        config.pop("prices_nudged_at", None)
        config.pop("prices_nudged_from", None)
        settings.save_config(config)


def command(action: str) -> str:
    """``tokenops prices [status|refresh|auto on|auto off]``."""
    config = settings.load_config()
    if action == "refresh":
        try:
            n = refresh()
        except (OSError, ValueError) as e:
            return f"Could not refresh prices: {e}. The saved prices still work offline."
        reset_nudges_if_refreshed()
        return f"Prices refreshed: {n} models from LiteLLM's public price list." + _stale_note()
    if action in ("auto on", "auto off"):
        config["prices_auto"] = action == "auto on"
        settings.save_config(config)
    when = dt.datetime.fromtimestamp(checked_at()).strftime("%Y-%m-%d")
    fetched = bool(settings.read_json(FILE).get("fetched_at"))
    auto = "on (refreshes when a day old)" if config.get("prices_auto") else "off"
    cmd = surface.current().prices
    return (
        f"Prices from {when} ({age_days()} days old, "
        f"{'refreshed by you' if fetched else 'shipped with the plugin'}).\n"
        f"  Auto refresh: {auto}{_stale_note()}\n"
        f"  {cmd} refresh      fetch the latest list prices now\n"
        f"  {cmd} auto on      refresh when a day old (one request to GitHub)"
    )


def _stale_note() -> str:
    """Name the shipped rows a refresh left alone, so their age is not hidden by the refresh."""
    left = not_refreshed()
    if not left:
        return ""
    from .prices import BUNDLED_AS_OF

    return (
        f"\n  Not in LiteLLM's list, so still the shipped prices from {BUNDLED_AS_OF}"
        f" (update the plugin to refresh them): {', '.join(left)}"
    )
