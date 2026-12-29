"""TokenOps for Codex CLI: the doctor and saver mode on Codex's session logs (stdlib only)."""

from tokenops_core import surface

CODEX = surface.Surface(
    name="Codex",
    model="Codex",
    slug="codex",
    default_model="gpt-6-sol",
    # No data_env: only the hooks get PLUGIN_DATA, not the shell that runs $tokenops:saver, so both use
    # ~/.tokenops/codex.
    cache_writes=False,  # OpenAI's automatic cache: no write premium in Codex's logs
    session_env=("CODEX_THREAD_ID", "CODEX_SESSION_ID"),
    ttl=600,  # OpenAI keeps an idle prompt cache about 5 to 10 minutes
    saver="$tokenops:saver on",
    doctor="$tokenops:doctor",
    prices="$tokenops:prices",
    compact="/compact",
    guard_new_first=True,
    clear="/new",
    install=(
        "  Warn me before the next one, in Codex:",
        "    codex plugin marketplace add theagentplane/tokenops, then $tokenops:saver on",
    ),
    share="github.com/theagentplane/tokenops",
    plan_note="Dollars are API list prices; on a ChatGPT plan they are usage against your limit.",
    provider="OpenAI",
    md_headings=False,  # the Codex CLI prints "### " and "<br>" as they are (card b34)
    mcp_files=("~/.codex/config.toml#toml", "{cwd}/.codex/config.toml#toml"),
    mcp_off="add enabled = false under [mcp_servers.{name}] in ~/.codex/config.toml",
    mcp_deferred=True,  # tool search is on by default since Codex 0.142.2
    mcp_keep="enabled_tools",
    mcp_switch="codex",
)

surface.use(CODEX)
