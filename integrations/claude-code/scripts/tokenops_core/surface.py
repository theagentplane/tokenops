"""The coding agent a plugin runs in: its names, commands and cache rules.

A plugin calls ``use(PROFILE)`` once at start; the report, the guard and the settings read
``current()``. The default is Claude Code, so the Claude Code plugin needs no call.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Surface:
    name: str  # the agent, as users call it: "Claude Code"
    model: str  # what does the work: "Claude"
    slug: str  # data folder name: ~/.tokenops/<slug>
    default_model: str  # priced when a model is unknown, and flagged
    data_env: str = ""  # env var for the data folder, if hooks AND commands get it
    session_env: tuple[str, ...] = ()  # env vars that give a command the session it runs in
    cache_writes: bool = True  # the provider bills writing the cache (Anthropic, some OpenAI)
    ttl: int = 300  # cache lifetime in seconds, when the log does not say
    window: str = "5-hour window"  # how the plan meters usage
    window_s: int = 5 * 3600
    saver: str = "/tokenops:saver on"
    doctor: str = "/tokenops:doctor"
    prices: str = "/tokenops:prices"
    compact: str = "/compact"
    clear: str = "/clear"
    #: The resume guard offers a new chat first and says that compacting an expired session reads
    #: all of it uncached too.
    guard_new_first: bool = False
    install: tuple[str, ...] = ()  # how to get saver mode when run outside the plugin
    share: str = "uvx tokenops doctor"
    plan_note: str = ""  # when the log has no billed amounts
    #: What the agent bills in, when its log records it per call: (unit, USD per unit), e.g.
    #: ("AI credits", 0.01). The report then shows that unit beside the dollars.
    credit: tuple[str, float] = ("", 0.0)
    #: How the doctor report is shown when not printed to a terminal: "markdown" where the model
    #: repeats it in a chat panel, "text" where a hook shows it as it is in a terminal, "plain"
    #: where it may land in a proportional font (``layout.FORMATS``).
    report: str = "markdown"
    #: The Markdown report uses headings and ``<br>``. False where the agent shows a heading's ``#``
    #: marks and HTML as they are (the Codex CLI): bold lines and " · " instead.
    md_headings: bool = True
    provider: str = "Anthropic"  # who meters the plan's windows
    idle_compaction: tuple[int, ...] | None = None  # agent version that compacts idle sessions
    #: MCP config files, as ``overhead.configured`` reads them (``path#key.key`` or ``path#toml``),
    #: for agents whose logs do not record which servers loaded.
    mcp_files: tuple[str, ...] = ()
    #: How to turn one MCP server off; ``{name}`` is the server.
    mcp_off: str = ""
    #: The agent sends only its MCP tools' names and loads a definition when it needs the tool
    #: (tool search), so an unused server costs little.
    mcp_deferred: bool = False
    #: Where the log names MCP tools without their server (Cursor): a pattern for any MCP call.
    #: A server then counts as unused only when no MCP tool was called at all. ``{name}`` in it
    #: stands for the server's name: any mention of the server then counts as a call.
    mcp_any: str = ""
    #: How ``mcp_switch`` switches a server off in this agent, with a control the agent documents:
    #: claude, codex, gemini, qwen, copilot, antigravity or opencode; '' where TokenOps can only say
    #: how (``mcp_off``).
    mcp_switch: str = ""
    #: Where the agent documents a list of the tools to keep per server (an allowlist), its name.
    mcp_keep: str = ""
    #: Savers this agent cannot run (``modes.SAVERS``), and why.
    cannot: dict[str, str] = field(
        default_factory=lambda: {"caveman": "TokenOps can only load it in Claude Code"}
    )


CLAUDE_CODE = Surface(
    name="Claude Code",
    model="Claude",
    slug="claude-code",
    default_model="claude-opus-5-5",
    # No data_env: only the hooks get CLAUDE_PLUGIN_DATA, not the shell that runs /tokenops:saver, so
    # both use ~/.tokenops/claude-code.
    session_env=("CLAUDE_CODE_SESSION_ID",),
    install=(
        "  Warn me before the next one, in Claude Code:",
        "    /plugin marketplace add theagentplane/tokenops, then /tokenops:saver on",
    ),
    plan_note="Dollars are API list prices; on a Claude plan they are usage against your limit.",
    idle_compaction=(2, 1, 299),
    mcp_off="run /mcp, pick it and choose Disable (per project)",
    mcp_deferred=True,
    mcp_switch="claude",
    cannot={},
)

_current = [CLAUDE_CODE]


def use(surface: Surface) -> None:
    _current[0] = surface


def current() -> Surface:
    return _current[0]
