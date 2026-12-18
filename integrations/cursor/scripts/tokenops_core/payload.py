"""What ``send-diagnostics`` may send: one closed schema, checked word by word.

Every value is a range or a word from a fixed list (``TELEMETRY.md`` describes each field). The only
free-form values are the plugin's version and a random id, and both must match a pattern. ``check``
refuses anything else, so a prompt, path, command or project name cannot get through even if a bug
puts one in: it is not on a list.
"""

from __future__ import annotations

import json
import re

from . import modes

SCHEMA = 1
LIMIT = 28_000  # bytes of JSON; a form answer holds about 30 KB

COUNTS = ("0", "1-4", "5-9", "10-19", "20-49", "50-99", "100-499", "500-1999", "2000+")
_COUNT_STEPS = (1, 5, 10, 20, 50, 100, 500, 2000)
DOLLARS = ("$0", "<$1", "$1-5", "$5-20", "$20-50", "$50-100", "$100-500", "$500+")
_DOLLAR_STEPS = (1e-9, 1, 5, 20, 50, 100, 500)
SHARES = ("0%", "<5%", "5-10%", "10-25%", "25-50%", "50-75%", "75-100%")
_SHARE_STEPS = (1e-9, 0.05, 0.10, 0.25, 0.50, 0.75)
TOKENS = ("0", "<1k", "1k-5k", "5k-20k", "20k-50k", "50k-150k", "150k-500k", "500k+")
_TOKEN_STEPS = (1, 1000, 5000, 20_000, 50_000, 150_000, 500_000)
CHANGES = (
    *("-50% or more", "-25 to -50%", "-10 to -25%", "-5 to -10%", "within 5%"),
    *("+5 to +10%", "+10 to +25%", "+25 to +50%", "+50% or more"),
)
_CHANGE_STEPS = (-0.50, -0.25, -0.10, -0.05, 0.05, 0.10, 0.25, 0.50)

AGENTS = (
    *("claude-code", "codex", "gemini-cli", "antigravity"),
    *("opencode", "copilot-cli", "qwen-code", "pi", "cursor"),
)
KINDS = ("input", "output", "cache_read", "cache_write")
TOP_CAUSES = {
    "CACHE EXPIRED": "cache_expired",
    "HUGE CONTEXT": "huge_context",
    "LONG LOOP": "long_loop",
    "BIG NEW INPUT": "big_new_input",
    "LONG REPLY": "long_reply",
}
#: Why a policy may have added cost. ``SEEN`` is logged as it happens, ``IN_AB`` comes from an A/B.
SEEN = ("reread_after_trim", "retry_after_rewrite", "held_prompt_resent")
IN_AB = ("extra_turns", "cache_break", "output_growth", "other")
TOOLS = ("shell", "read", "search", "edit", "web", "mcp", "other")
_TOOL_WORDS = (
    ("mcp", "mcp"),
    *((w, "shell") for w in ("bash", "shell", "exec", "command", "terminal")),
    *((w, "web") for w in ("web", "fetch", "browser", "http")),
    *((w, "search") for w in ("grep", "glob", "search", "find", "list", "ls")),
    *((w, "edit") for w in ("edit", "write", "patch", "replace", "notebook")),
    *((w, "read") for w in ("read", "view", "cat", "file")),
)
FAMILIES = (
    *("opus", "sonnet", "haiku", "fable", "codex", "gpt", "gemini", "gemma", "qwen"),
    *("deepseek", "llama", "mistral", "grok", "kimi", "glm", "other"),
)


def _bucket(value: float, names: tuple[str, ...], steps: tuple) -> str:
    return names[sum(value >= s for s in steps)]


def count(n: float) -> str:
    return _bucket(n, COUNTS, _COUNT_STEPS)


def dollars(usd: float) -> str:
    return _bucket(usd, DOLLARS, _DOLLAR_STEPS)


def share(part: float) -> str:
    return _bucket(part, SHARES, _SHARE_STEPS)


def tokens(n: float) -> str:
    return _bucket(n, TOKENS, _TOKEN_STEPS)


def change(ratio: float) -> str:
    return _bucket(ratio, CHANGES, _CHANGE_STEPS)


def tool_category(tool: str) -> str:
    """What kind of tool it is; its own name can be a private MCP server's."""
    name = tool.lower()
    return next((kind for word, kind in _TOOL_WORDS if word in name), "other")


def family(model: str) -> str:
    """The model's family; its full name can be a private deployment's."""
    name = model.lower()
    return next((f for f in FAMILIES if f in name), "other")


_AB = {
    "sessions_on": COUNTS,
    "sessions_off": COUNTS,
    "result": ("early", "saves", "costs", "unclear"),
    "change": CHANGES,
    "change_by_kind": {k: CHANGES for k in KINDS},
    "extra_cost_from": [{"cause": IN_AB, "share": SHARES}],
}
_POLICY = {
    "policy": tuple(modes.SAVERS),
    "mode": modes.MODES,
    "acted": COUNTS,
    "tokens_cut": TOKENS,
    "saved": DOLLARS,
    "ab": _AB,
    "seen": [{"cause": SEEN, "count": COUNTS, "cost_share": SHARES}],
    "cut_sizes": {t: COUNTS for t in TOKENS},
    "tools": {t: COUNTS for t in TOOLS},
}
#: A dict lists the keys allowed, a tuple the values, a list holds one shape, a pattern must match.
ALLOWED = {
    "schema_version": (SCHEMA,),
    "submission_id": re.compile(r"[0-9a-f]{32}"),
    "agent": AGENTS,
    "plugin_version": re.compile(r"[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}|unknown"),
    "window_days": tuple(range(1, 31)),
    "saver": ("on", "off"),
    "sessions": COUNTS,
    "prompts": COUNTS,
    "model_calls": COUNTS,
    "spend": DOLLARS,
    "spend_by_kind": {k: SHARES for k in KINDS},
    "context_size": TOKENS,
    "models": {f: SHARES for f in FAMILIES},
    "top_causes": [{"cause": tuple(TOP_CAUSES.values()), "share": SHARES}],
    "policies": [_POLICY],
    "shortened": (True,),
}


def check(value, allowed=None, where: str = "payload") -> None:  # type: ignore[no-untyped-def]
    """Raise ValueError if anything in ``value`` is not on the list. Never repeats the value."""
    allowed = ALLOWED if allowed is None else allowed
    if isinstance(allowed, dict):
        ok = isinstance(value, dict) and all(isinstance(k, str) and k in allowed for k in value)
        for k, v in value.items() if ok else ():
            check(v, allowed[k], f"{where}.{k}")
    elif isinstance(allowed, list):
        ok = isinstance(value, list)
        for item in value if ok else ():
            check(item, allowed[0], f"{where}[]")
    elif isinstance(allowed, re.Pattern):
        ok = isinstance(value, str) and bool(allowed.fullmatch(value))
    else:
        ok = any(type(value) is type(a) and value == a for a in allowed)
    if not ok:
        raise ValueError(f"{where} holds something the schema does not allow")


def encode(data: dict) -> str:
    """The checked payload as compact JSON, with detail left out if it would not fit the form."""
    check(data)
    text = _dump(data)
    for detail in ("cut_sizes", "tools", "seen", "ab"):
        if len(text.encode()) <= LIMIT:
            return text
        policies = [{k: v for k, v in p.items() if k != detail} for p in data["policies"]]
        data = {**data, "policies": policies, "shortened": True}
        text = _dump(data)
    if len(text.encode()) > LIMIT:
        raise ValueError("payload is too large to send")
    return text


def _dump(data: dict) -> str:
    return json.dumps(data, separators=(",", ":"))
