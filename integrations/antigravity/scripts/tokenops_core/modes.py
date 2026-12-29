"""Each saver's setting: ``on``, ``off`` or ``ab``, kept in the plugin's settings file.

``config.json`` in the data folder (``settings``) holds ``{"saver": true, "savers": {"rtk": "ab"}}``.
``saver on`` is the main switch; ``savers`` says what each one does while it is on, and one that is
not listed has its default. With ``ab`` the saver is on in a random half of sessions, drawn once per
session, so ``evaluate`` can compare the halves. Nothing here changes a setting by itself.
"""

from __future__ import annotations

import random

from . import settings, surface

#: Every saver, and what it does, in the order ``saver status`` lists them.
SAVERS = {
    "resume_guard": "holds the first message after the cache expires, once",
    "rtk": "compacts shell output with RTK",
    "trim": "cuts a very large tool result to its start and end",
    "loop_guard": "stops a call that keeps returning the same thing",
    "cap": "stops the agent at your spend caps until you lift them",
    "prune": "hides comments and docstrings in code the agent reads",
    "caveman": "asks for terse replies, with caveman's own rules",
    "mcp": "switches off MCP servers you never call or that never start",
    "keepwarm": "pings the 1-hour prompt cache while you are away",
    "skills": "lists the skills you never use by name only",
}
DEFAULTS = {  # the others are on
    "caveman": "off",
    "prune": "off",
    "mcp": "off",
    "keepwarm": "off",
    "skills": "off",
}
#: The SDK policy behind a saver, under its own name in the engine and the action log.
SDK = {
    "trim": "tool_output_cap",
    "loop_guard": "progress_guard",
    "prune": "tool_output_prune",
    "cap": "cost_budget",
}
NAME_OF = {sdk: name for name, sdk in SDK.items()}
MODES = ("on", "off", "ab")
#: Savers that cannot run in a random half of sessions, and why.
NO_AB = {
    "cap": "a limit you set is never skipped at random.",
    "mcp": "a server it switches off is off for every session.",
    "skills": "a skill it shortens is short in every session.",
}


def saver_name(word: str) -> str | None:
    """The saver a user means: ``loop-guard``, ``loop_guard`` or the SDK's ``progress_guard``."""
    name = word.strip().lower().replace("-", "_")
    name = NAME_OF.get(name, name)
    return name if name in SAVERS else None


def why_not(name: str) -> str:
    """Why this agent cannot run the saver, or ''."""
    s = surface.current()
    if name == "keepwarm" and s.slug != "claude-code":
        return "only the Claude Code plugin can wake an idle session"
    if name == "skills" and s.slug != "claude-code":
        return "only Claude Code has a setting to list a skill by name only"
    return s.cannot.get(name, "")


def _caps(config: dict) -> list[dict]:
    from . import caps

    return caps.load(config)


def mode(name: str, config: dict | None = None) -> str:
    """``on``, ``off`` or ``ab``. Also reads what 0.5 and earlier plugins wrote."""
    config = settings.load_config() if config is None else config
    if why_not(name) or (name == "cap" and not _caps(config)):
        return "off"
    chosen = config.get("savers")
    value = chosen.get(name) if isinstance(chosen, dict) else None
    if isinstance(value, bool):  # a file edited by hand
        value = "on" if value else "off"
    if value in MODES and not (name in NO_AB and value == "ab"):
        return value
    policies = config.get("policies")
    if isinstance(policies, dict) and SDK.get(name) in policies:
        return "off" if policies[SDK[name]] in (None, False) else "on"
    decided = config.get("decisions")  # the A/B of earlier versions turned some off by itself
    if isinstance(decided, dict) and decided.get(name) == "off":
        return "off"
    return DEFAULTS.get(name, "on")


def active(name: str, session_id: str) -> bool:
    """Whether the saver acts in this session (the main switch is checked by the caller)."""
    value = mode(name)
    if value != "ab":
        return value == "on"
    # A session that began before ``ab`` was set has no draw: the saver acts, and it is not counted.
    return settings.load_session(session_id or "unknown").get("arms", {}).get(name, True)


def start_session(session_id: str, log: str, ready: dict[str, bool]) -> None:
    """Draw this session's half for every saver set to ``ab``; kept on resume and compaction.

    ``log`` is where the session's usage can be read later. ``ready`` says whether a saver that needs
    another tool (RTK, caveman) can run at all; one that cannot is not drawn.
    """
    config = settings.load_config()
    if not config.get("saver"):
        return
    sid = session_id or "unknown"
    state = settings.load_session(sid)
    if "arms" in state:
        return
    state["arms"] = {
        name: random.random() < 0.5
        for name in SAVERS
        if mode(name, config) == "ab" and ready.get(name, True)
    }
    state["transcript_path"] = log
    settings.save_session(sid, state)


def set_mode(config: dict, words: list[str]) -> str:
    """``<saver>[,<saver>] on|off|ab`` into ``config``: '' when done, else what is wrong."""
    if len(words) < 2 or words[-1].lower() not in MODES:
        return f"Use: set <saver> on|off|ab. Savers: {', '.join(SAVERS)}"
    value = words[-1].lower()
    names = [w for word in words[:-1] for w in word.split(",") if w]
    chosen = config.get("savers")
    chosen = dict(chosen) if isinstance(chosen, dict) else {}
    for word in names:
        name = saver_name(word)
        if name is None:
            return f"No saver called {word}. Savers: {', '.join(SAVERS)}"
        if value != "off" and why_not(name):
            return f"{surface.current().name} cannot run {name}: {why_not(name)}"
        if name in NO_AB and value == "ab":
            return f"{name} can be on or off: {NO_AB[name]}"
        if name == "cap" and value == "on" and not _caps(config):
            return "Set an amount first: saver cap <dollars> [session|day|week]"
        chosen[name] = value
    config["savers"] = chosen
    return ""


def status_lines(tools: dict[str, str]) -> list[str]:
    """One line per saver. ``tools``: for RTK and caveman, "on ..." or "off (why)" as installed."""
    lines = []
    for name, what in SAVERS.items():
        value, note = mode(name), what
        if why_not(name):
            value, note = "n/a", why_not(name)
        elif value != "off" and tools.get(name, "on").startswith("off"):
            value, note = "off", tools[name][3:].strip(" ()")
        elif name == "cap" and value == "off":
            note = "set one with: cap <dollars> [session|day|week]"
        elif value == "ab":
            note = f"{what} (in a random half of sessions)"
        lines.append(f"  {name:12s}  {value:3s}  {note}")
    return lines
