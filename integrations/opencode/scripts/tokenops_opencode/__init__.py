"""TokenOps for opencode: the doctor and saver mode on opencode's session database (stdlib only)."""

from tokenops_core import surface

OPENCODE = surface.Surface(
    name="opencode",
    model="your model",
    slug="opencode",
    default_model="claude-sonnet-5-5",  # opencode runs any provider; unknown models are flagged
    cache_writes=True,  # opencode logs cache writes per call (Anthropic bills them; others log 0)
    ttl=300,
    window="day",  # opencode itself has no plan window; API keys bill per day
    window_s=86400,
    saver="/tokenops-saver on",
    doctor="/tokenops-doctor",
    prices="/tokenops-prices",
    compact="/compact",
    clear="/new",
    install=(
        "  Warn me before the next one, in opencode:",
        "    git clone https://github.com/theagentplane/tokenops",
        "    opencode plugin ./tokenops/integrations/opencode -g, then /tokenops-saver on",
    ),
    share="github.com/theagentplane/tokenops",
    plan_note=(
        "Dollars are API list prices. Models TokenOps has no price for (opencode's free models,"
        " for one) are priced as Claude Sonnet 5.5, to show where usage goes."
    ),
    provider="your provider",
    mcp_files=(
        "~/.config/opencode/opencode.json#mcp.servers",
        "~/.config/opencode/opencode.json#mcp",
        "~/.config/opencode/opencode.jsonc#mcp.servers",
        "~/.config/opencode/opencode.jsonc#mcp",
        "{cwd}/opencode.json#mcp.servers",
        "{cwd}/opencode.json#mcp",
        "{cwd}/opencode.jsonc#mcp.servers",
        "{cwd}/opencode.jsonc#mcp",
    ),
    mcp_off='set "enabled": false for it in opencode.json',
    mcp_switch="opencode",
)

surface.use(OPENCODE)
