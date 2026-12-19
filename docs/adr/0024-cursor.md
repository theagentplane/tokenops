# 0024. TokenOps for Cursor: hooks record each turn's tokens in a local ledger the doctor reads

| Field | Value |
|---|---|
| Status | Proposed |
| Date | 2026-12-18 |
| Deciders | Susheem Koul |

## Context

Cursor (renamed Grok Build on 2026-11-30; its `.cursor` folders, hook names and plugin format are
unchanged) is the largest agent IDE, and TokenOps had no plugin for it. Every other plugin's doctor
reads the agent's own session logs (ADR 0013). Cursor's local transcripts hold no token usage, so
that is not possible here.

Since August 2026 the `afterAgentResponse` and `stop` hooks carry `input_tokens` (cache reads and
writes included), `output_tokens`, `cache_read_tokens` and `cache_write_tokens`: cumulative for the
parent agent's turn, optional, and absent in `cursor-agent -p`, for subagents and for reasoning
(Cursor staff on forum.cursor.com, threads 168317 and 169059). Plugins (`.cursor-plugin/plugin.json`)
ship skills and command hooks. `beforeSubmitPrompt` can hold a prompt (`continue: false`),
`preToolUse` can replace a tool's input (`updated_input`), and `postToolUse` can add context, or
replace the output of MCP tools only (`updated_mcp_tool_output`). On Windows the IDE runs hook
commands in PowerShell, and a plugin's relative command paths resolve from the plugin's folder.

## Options considered

### Option A: a plugin whose hooks write a local ledger

The usage hooks append each turn's tokens to `~/.tokenops/cursor/turns.jsonl`, with the prompt
(`beforeSubmitPrompt`) and one row per tool call (`postToolUse`). The doctor prices one record per
turn and counts it as 1 + its tool calls model calls (`Call.n`, new in the core), so the per-call
context and the loop count stay meaningful. Saver mode maps the governor onto the hooks above.

- Good: works for every Cursor user, offline, with the shared core; saver mode gets the resume guard
  and the spend cap, which Copilot CLI cannot have.
- Bad: no history before install, no subagents; the per-call context is an average.

### Option B: read Cursor's Admin API usage events

- Good: history and subagents.
- Bad: team accounts and an admin key only; sends a request off the machine.

## Decision

We will ship Option A. Option B can be added later as an opt-in for teams. One hook command works on
every OS: `./bin/tokenops hook <event>` runs the `sh` launcher on macOS and Linux, and Windows
PowerShell resolves it to `bin/tokenops.cmd` (checked on PowerShell 5.1), which skips the Store Python
alias. The trim replaces only MCP results; for Cursor's own tools it leaves the agent a note.

## Consequences

- **Good:** nine agents on one core; the core's `Call.n` lets any agent that reports usage per turn
  reuse the report.
- **Bad or risky:** the token fields are undocumented on Cursor's hooks page and may change; the ledger
  grows by a few lines per turn and is never rotated yet.
- **Follow-ups:** marketplace listing; the Admin API option for teams. Prices for Cursor's own models
  (Composer, Grok) landed later: `-fast` and `-500k` keep their own rows, since Cursor's fast mode is not
  always 2x.

## Impact on other repositories

None.

## Links

ADR 0013, 0017, 0018, 0021. Board card s11.
