"""TokenOps for Qwen Code: the doctor and saver mode on Qwen Code's chat logs (stdlib only)."""

from tokenops_core import surface

QWEN_CODE = surface.Surface(
    name="Qwen Code",
    model="Qwen",
    slug="qwen-code",
    default_model="claude-sonnet-5-5",  # Qwen Code runs any provider; unknown models are flagged
    cache_writes=False,  # a break shows up as uncached input
    ttl=300,
    window="day",
    window_s=86400,
    compact="/compress",
    clear="/clear",
    install=(
        "  Warn me before the next one, in Qwen Code:",
        "    git clone https://github.com/theagentplane/tokenops",
        "    qwen extensions install ./tokenops/integrations/qwen-code, then /tokenops:saver on",
    ),
    share="github.com/theagentplane/tokenops",
    plan_note=(
        "Dollars are API list prices; models not in TokenOps' price book (Qwen's own among them) are"
        " priced as Claude Sonnet 5.5, so read them as where usage goes, not a bill."
    ),
    report="text",  # a hook shows the report as it is, with no model call
    provider="your provider",
    mcp_files=("~/.qwen/settings.json#mcpServers", "{cwd}/.qwen/settings.json#mcpServers"),
    mcp_off="run /mcp in Qwen Code, pick it and choose Disable",
    mcp_deferred=True,  # Qwen Code 0.30 defers MCP tool definitions (DiscoveredMCPTool)
    mcp_switch="qwen",  # adds it to mcp.excluded, as Qwen Code's /mcp Disable does
)

surface.use(QWEN_CODE)
