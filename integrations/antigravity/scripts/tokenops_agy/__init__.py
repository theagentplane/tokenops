"""TokenOps for Antigravity CLI: the doctor and saver mode on agy's transcripts (stdlib only)."""

from tokenops_core import surface

ANTIGRAVITY = surface.Surface(
    name="Antigravity",
    model="Gemini",
    slug="antigravity",
    default_model="gemini-4-hydrogen",
    data_env="PLUGIN_DATA",
    cache_writes=False,  # Gemini's implicit cache: cached input is cheaper, writing it is free
    ttl=300,  # Google keeps an implicit cache for minutes
    window="day",
    window_s=86400,
    saver="/tokenops:saver on",
    doctor="/tokenops:doctor",
    prices="/tokenops:prices",
    compact="/compact",
    clear="/new",
    install=(
        "  Warn me before the next one, in Antigravity:",
        "    agy plugin install https://github.com/theagentplane/tokenops/tree/main/integrations/antigravity,",
        "    then /tokenops:saver on",
    ),
    share="github.com/theagentplane/tokenops",
    plan_note="Dollars are Gemini API list prices; on a free or plan quota they are usage, not a bill.",
    report="plain",  # when the surface is unknown; see hooks.report_format
    provider="Google",
    mcp_files=("~/.gemini/config/mcp_config.json#mcpServers",),
    mcp_off='set "disabled": true for it in ~/.gemini/config/mcp_config.json',
    mcp_deferred=True,  # Antigravity loads MCP tools lazily by default
    mcp_any="{name}",  # how its transcripts name MCP tools is not known yet: any mention counts
    mcp_switch="antigravity",
    cannot={
        **{
            s: "Antigravity's hooks do not see tool output" for s in ("trim", "loop_guard", "prune")
        },
        "caveman": "TokenOps can only load it in Claude Code",
    },
)

surface.use(ANTIGRAVITY)
