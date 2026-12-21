# 0028. Saver mode switches off the MCP servers you never call or that never start, and leaves alone the ones you turn back on

| Field | Value |
|---|---|
| Status | Proposed |
| Date | 2026-12-21 |
| Deciders | Susheem Koul |

## Context

The doctor names MCP servers that are set up but were not called (ADR 0027). The user still had to
find each agent's own way to turn one off, and do it again as servers come and go. The saving is small
where the agent defers tool definitions (one Claude Code user, card h10: 11 servers, 2.6% of usage over
30 days) and larger where every definition goes with every call (Gemini CLI, opencode).

What each agent documents, tested with the installed command lines in throwaway homes on 2026-12-21
(Qwen Code from its docs only):

| Agent | Documented control TokenOps uses | Reaches |
|---|---|---|
| Claude Code 2.1.351 | `deniedMcpServers` in `~/.claude/settings.json` | every project |
| Codex 0.178.0 | `enabled = false` in the `config.toml` that sets the server up | that file's projects |
| Gemini CLI 0.74.0 | `mcp.excluded` in the project's `.gemini/settings.json` (adds to the user's) | the project |
| Qwen Code | `mcp.excluded` in the project's `.qwen/settings.json` | the project |
| opencode 1.19.6 | `"enabled": false` in the project's `opencode.json`; `"disabled": true` on the server in the newer `mcp.servers` layout | the project; the file's projects |
| Copilot CLI 1.0.129 | `copilot mcp disable` | every project |
| Antigravity 1.6.1 | `agy mcp disable` | every project |
| Cursor, Pi | none; no MCP | report only |

Only Claude Code's logs were found to record each start of a server and why it failed.

## Options considered

### Option A: write what each agent's own toggle writes

- Good: one way for every agent, per project in Claude Code.
- Bad: some of those are files the agent keeps for itself (`~/.claude.json`, which a running Claude Code
  rewrites from memory; Gemini CLI's `mcp-server-enablement.json`). Susheem ruled this out: TokenOps must
  not go around the agent's own controls.

### Option B: only documented settings and commands, run by the user each time

- Good: nothing changes unasked.
- Bad: two more commands (off, on) to know, and to run again for every new server.

### Option C: the same controls, as a saver that acts at a session's start

- Good: one switch, like the other savers; it keeps up by itself.
- Bad: it changes agent settings without asking each time, so it must say so and be easy to undo.

## Decision

We will do Option C (Susheem, 2026-12-21). The saver is `mcp`, off until `saver set mcp on`.

- **What:** a server known for 7 days and not called in them, or whose last 10 starts all failed.
  Where the switch is per project, only that project's calls count; else every project's.
- **When:** a background scan, once a day, reads the logs, because a hook has 10 seconds. The next
  session start checks that no session called the server since, switches it off and says so. It takes
  effect from the session after.
- **Telling:** the first time in a project, each server, why, and how to undo it; then one line each.
- **Turning back on:** `saver mcp restore`, or the agent itself, which TokenOps notices. Either way it
  leaves the server alone for 14 days.
- **Memory:** `mcp.json` in TokenOps' data folder, per project (git root), with a global part for agents
  whose switch covers every project.
- **Files in git:** a project settings file that git tracks belongs to the team, so TokenOps does not
  change it. It uses the user's file, or gives the step by hand.
- **Codex is not switched per project,** although its project `config.toml` can do it: with the server
  later removed from the user's file, the leftover override makes Codex refuse to start in that
  project ("invalid transport"), and no hook runs to repair it.
- **Tools:** where every definition is sent (Gemini CLI), a server in use is cut to the tools called in
  the period with the agent's allowlist (`includeTools`; `enabled_tools` is ready for a Codex without tool
  search). A list the user set stays.

## Consequences

- **Good:** one switch in seven agents, every change recorded, backed up and undone exactly.
- **Bad or risky:** a server used less than once in 7 days goes off until restored. A server denied in
  Claude Code leaves `/mcp`, with no sign there of why, and `claude -p` warns that a denied claude.ai connector is "blocked by
  enterprise policy", so `saver mcp` explains that wording. The desktop app hands connectors to its own
  sessions another way, and the docs do not say the deny list covers them. Copilot CLI and
  Antigravity show nothing from a session-start hook, so the next TokenOps command tells the user. A
  tool cut from a Gemini CLI server is unknown to the model until restored.
- **Not known:** the size of a server in agents that do not log it, so the doctor flags a large session
  start and the calls per tool, not a size per server.
- **Follow-ups:** Claude Code plugin servers (`plugin:<plugin>:<server>`); how Antigravity and Copilot
  CLI logs name MCP tools (any mention of a server counts as a call for now); a live test in Qwen Code.

## Impact on other repositories

None.

## Links

Card h11 on the TokenOps board; ADR 0027 (unused MCP servers); ADR 0013 (shared core).
