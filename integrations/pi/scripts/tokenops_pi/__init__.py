"""TokenOps for Pi: the doctor and saver mode on Pi's session files (stdlib only)."""

from tokenops_core import surface

PI = surface.Surface(
    name="Pi",
    model="Pi",
    slug="pi",
    default_model="claude-sonnet-5-5",  # Pi runs any provider; unknown models are flagged
    cache_writes=False,  # providers differ, so new input and cache writes are counted together
    ttl=300,
    window="day",
    window_s=86400,
    saver="/tokenops-saver on",
    doctor="/tokenops-doctor",
    prices="/tokenops-prices",
    compact="/compact",
    clear="/new",
    install=(
        "  Warn me before the next one, in Pi:",
        "    git clone https://github.com/theagentplane/tokenops",
        "    pi install ./tokenops/integrations/pi, then /tokenops-saver on",
    ),
    share="github.com/theagentplane/tokenops",
    plan_note=(
        "Dollars are API list prices; models not in TokenOps' price book (local models among them)"
        " are priced as Claude Sonnet 5.5, so read them as where usage goes, not a bill."
    ),
    report="text",  # a hook shows the report as it is, with no model call
    provider="your provider",
    cannot={
        "caveman": "TokenOps can only load it in Claude Code",
        "mcp": "Pi has no MCP servers",
    },
)

surface.use(PI)
