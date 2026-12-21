# 0027. The doctor names what every call starts with, and the MCP servers and skills never used

| Field | Value |
|---|---|
| Status | Proposed |
| Date | 2026-12-21 |
| Deciders | Susheem Koul |

## Context

Fixed overhead (the system prompt, tool definitions, MCP servers and skills sent before the
conversation on every call) was 38% of a real 7-day Claude Code run (card t6), and the doctor only
said "turn off MCP servers and tools you don't use". Measured on 175 Claude Code sessions (v2.1.351,
30 days, card h10): the context before the first reply had a median of 70k tokens. Claude Code,
Codex (0.142.2 and later) and Copilot CLI defer MCP tool definitions (tool search), so a loaded
server costs only its one-line tool names and its instructions: all MCP servers together were
about 12k characters (~3k tokens), against ~31k characters of system prompt and ~20k of skill
listing. About 15 loaded servers were never called. Gemini CLI, opencode and Cursor send every MCP
tool definition on every call.

## Options considered

### Option A: unused MCP servers only, from each agent's config

- Good: one rule for every agent.
- Bad: in the agents that defer tools it finds about 2k tokens a call and misses the larger parts.

### Option B: name the parts of the start, and flag MCP servers and skills never used

- Good: shows where the start really goes, with measured sizes where the log has them.
- Bad: only Claude Code's log records the start (as attachments), so the breakdown is Claude Code's.

## Decision

We will do Option B (Susheem chose it on 2026-12-21). A new core module, `overhead`, holds a
`Start` per session (parts and per-server, per-skill sizes in characters, read by the surface) and
`unused()`: servers and skills loaded in at least 3 sessions and never called in the period,
priced as their share of each call's input cost, like `checks.overhead`. Claude Code's reader fills
`Start` from `prompt_snapshot`, `skill_listing`, `deferred_tools_delta`, `mcp_instructions_delta`
and `agent_listing_delta`; servers the Claude apps add themselves (`ccd_*` and the like) are never
flagged, since `/mcp` cannot turn them off. Skills count as used by the Skill tool or a typed slash
command.

Agents whose logs do not record the start declare their MCP config files (`Surface.mcp_files`). A
server set up there is unused when no log in the period names its tools, matched by how each agent
spells them (`mcp__s__t`, `mcp_s_t`, `s_t`, a `server` field). Where the log does not name the
server (Cursor), only "no MCP call at all" counts; where the spelling is not documented (Copilot
CLI), any mention of the name counts as a call. These findings have no size, because the logs have
none. Qwen Code (tools unprefixed) and Antigravity (spelling unknown) are left out until a real log
with an MCP call shows how they name them; Pi has no MCP.

## Consequences

- **Good:** the fixed-overhead finding says what the 70k tokens are, and gives a fix per server.
- **Bad or risky:** sizes are characters / 4. A missing or unreadable log flags nothing, so the
  rule errs toward silence. Cursor's ledger now marks MCP calls (`"mcp": true`) and only finds
  unused servers from then on.
- **Follow-ups:** Qwen Code and Antigravity MCP spelling; per-project scoping of the finding.

## Impact on other repositories

None.

## Links

Card h10 on the TokenOps board; ADR 0009 (one price source); ADR 0013 (shared core).
