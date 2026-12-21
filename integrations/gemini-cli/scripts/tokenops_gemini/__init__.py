"""TokenOps for Gemini CLI: the doctor and saver mode on Gemini CLI's chat logs (stdlib only)."""

from tokenops_core import surface

GEMINI_CLI = surface.Surface(
    name="Gemini CLI",
    model="Gemini",
    slug="gemini-cli",
    default_model="gemini-3.8-flash",
    cache_writes=False,  # Gemini's implicit cache: cached input is cheaper, writing it is free
    ttl=300,  # Google keeps an implicit cache for minutes
    window="day",  # Gemini quotas reset daily
    window_s=86400,
    compact="/compress",
    clear="/clear",
    install=(
        "  Warn me before the next one, in Gemini CLI:",
        "    git clone https://github.com/theagentplane/tokenops",
        "    gemini extensions install tokenops/integrations/gemini-cli, then /tokenops:saver on",
    ),
    share="github.com/theagentplane/tokenops",
    plan_note="Dollars are Gemini API list prices; on a free or plan quota they are usage, not a bill.",
    report="text",  # a hook shows the report as it is, with no model call
    provider="Google",
    mcp_files=("~/.gemini/settings.json#mcpServers", "{cwd}/.gemini/settings.json#mcpServers"),
    mcp_off="run /mcp disable {name} in Gemini CLI",
    mcp_switch="gemini",  # writes ~/.gemini/mcp-server-enablement.json, as /mcp disable does
)

surface.use(GEMINI_CLI)
