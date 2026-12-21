"""TokenOps for Cursor: the doctor and saver mode from Cursor's hooks (stdlib only).

Cursor (renamed Grok Build in November 2026; its folders and hook names are unchanged) keeps no
token usage in its local transcripts. Its ``afterAgentResponse`` and ``stop`` hooks carry the
parent agent's tokens for each turn, so this plugin records them in a local ledger
(``ledger``) and the doctor reads that: usage from the day the plugin was installed.
"""

from tokenops_core import surface

CURSOR = surface.Surface(
    name="Cursor",
    model="the model",
    slug="cursor",
    default_model="claude-sonnet-5-5",  # Cursor routes to many models; unknown ones are flagged
    # No data_env: the skills run in the agent's shell, which lacks the hooks' variables, so hooks
    # and skills share ~/.tokenops/cursor.
    cannot={
        "caveman": "TokenOps can only load it in Claude Code",
        "mcp": "Cursor has no setting or command that switches a server off",
    },
    # Cursor's models mix providers; Grok and OpenAI bill no cache write, so uncached input is
    # what a break re-buys
    cache_writes=False,
    ttl=300,
    window="day",
    window_s=86400,
    saver="/tokenops-saver on",
    doctor="/tokenops-doctor",
    prices="/tokenops-prices",
    compact="/summarize",
    clear="a new chat",
    install=(
        "  Warn me before the next one, in Cursor:",
        "    install the TokenOps plugin (github.com/theagentplane/tokenops, integrations/cursor),",
        "    then /tokenops-saver on",
    ),
    share="github.com/theagentplane/tokenops",
    plan_note=(
        "Dollars are API list prices for the model each turn used; Cursor bills its own rates"
        " against your plan, so read them as where usage goes. Subagents are not counted."
    ),
    provider="Cursor",
    mcp_files=("~/.cursor/mcp.json#mcpServers", "{cwd}/.cursor/mcp.json#mcpServers"),
    mcp_off="switch it off in Cursor Settings, Tools & MCP",
    mcp_any=r'"mcp": true',  # the ledger marks MCP calls; Cursor's tool names omit the server
)

surface.use(CURSOR)
