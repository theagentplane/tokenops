"""TokenOps for GitHub Copilot CLI: the doctor and saver mode on Copilot CLI's session logs (stdlib only)."""

from tokenops_core import surface

COPILOT_CLI = surface.Surface(
    name="Copilot CLI",
    model="Copilot",
    slug="copilot-cli",
    default_model="claude-sonnet-5-5",  # Copilot routes to many models; unknown ones are flagged
    # No data_env: the skills run in the model's shell, which lacks COPILOT_PLUGIN_DATA, so hooks
    # and skills share ~/.tokenops/copilot-cli.
    cannot={
        **{s: "Copilot CLI's hooks cannot hold a message" for s in ("resume_guard", "cap")},
        "caveman": "TokenOps can only load it in Claude Code",
    },
    cache_writes=False,  # Copilot bills AI credits; a break shows up as uncached input
    ttl=300,
    window="day",
    window_s=86400,
    saver="/tokenops-saver on",
    doctor="/tokenops-doctor",
    prices="/tokenops-prices",
    compact="/compact",
    clear="/clear",
    install=(
        "  Warn me before the next one, in a terminal:",
        "    copilot plugin install theagentplane/tokenops:integrations/copilot-cli",
        "  then /tokenops-saver on in Copilot CLI",
    ),
    share="github.com/theagentplane/tokenops",
    plan_note=(
        "Dollars are API list prices for the model each call used; Copilot bills AI credits, so"
        " read them as where usage goes."
    ),
    credit=("AI credits", 0.01),  # read per call from the session logs (events.billed)
    provider="GitHub",
    mcp_files=(
        "~/.copilot/mcp-config.json#mcpServers",
        "{cwd}/.mcp.json#mcpServers",
        "{cwd}/.github/mcp.json#mcpServers",
    ),
    mcp_off="run copilot mcp disable {name}",
    mcp_switch="copilot",  # ~/.copilot/settings.json disabledMcpServers, as copilot mcp disable
    mcp_deferred=True,  # Copilot CLI's tool search
    mcp_any="{name}",  # how its log names a server's tools is not documented: any mention counts
)

surface.use(COPILOT_CLI)
