# 0028. Saver mode turns off the MCP servers you never call, only when you ask, and turns them back on

| Field | Value |
|---|---|
| Status | Proposed |
| Date | 2026-12-21 |
| Deciders | Susheem Koul |

## Context

The doctor names MCP servers that are set up but were not called in the period (ADR 0027). The user
still had to find each agent's own way to turn one off. Agents differ: Gemini CLI sends every MCP tool
definition on every call; Claude Code, Codex, Copilot CLI, Antigravity and (in its 0.30 code) Qwen
Code defer them, so an unused server there costs its tool names and instructions (measured on one
Claude Code user, card h10: 11 servers, 2.6% of usage over 30 days). Each agent keeps the switch in its
own place, checked in the agents' code on 2026-12-21:

| Agent | Where its own toggle writes "off" |
|---|---|
| Claude Code | `/mcp` writes `~/.claude.json` `projects[<path>].disabledMcpServers`, per project, in a file a running Claude Code rewrites from memory. `deniedMcpServers` in the user's `~/.claude/settings.json` blocks a server by name in every project |
| Codex | `enabled = false` in the server's `[mcp_servers.<name>]` table of `config.toml` |
| Gemini CLI | `~/.gemini/mcp-server-enablement.json`, `{"<name>": {"enabled": false}}` (0.74.1's `gemini mcp disable` exits 0 without doing it: it looks the name up in the wrong object) |
| Qwen Code | `mcp.excluded` in the `settings.json` that sets the server up |
| Copilot CLI | `disabledMcpServers` in `~/.copilot/settings.json` (`copilot mcp disable`) |
| Antigravity | `"disabled": true` in `~/.gemini/config/mcp_config.json` |
| opencode | `"enabled": false` on the server in `opencode.json` |
| Cursor | the `/mcps` toggle only; Pi has no MCP |

## Options considered

### Option A: run each agent's own `mcp disable` command

- Good: the agent owns its file format.
- Bad: only Gemini CLI, Copilot CLI and Antigravity have one, Gemini CLI's does nothing in 0.74.1,
  and running another CLI from a hook or skill depends on PATH and Windows launchers.

### Option B: write what the agent's own toggle writes, with a record and a backup

- Good: one tested code path per agent; the agent shows the server as disabled and its own toggle
  turns it back on.
- Bad: TokenOps depends on each file's layout, so a change there needs a release.

## Decision

We will do Option B, as an action the user runs, never on its own (Susheem, 2026-12-21).
`saver mcp-off [days]` (default 30) is a dry run: the servers the doctor finds unused, and for each
the exact file and change. `saver mcp-off [days] apply <name>... | all` turns the picked ones off,
only from that list. Each change is recorded, with the value it replaced, in `mcp-off.json` in the
data folder, and each file is copied to `mcp-backups/` before its first change. `saver mcp-on
[<name>... | all]` undoes only what TokenOps changed, so later edits stay. Claude Code
is the exception to writing what the toggle writes: TokenOps adds `{"serverName": <name>}` entries to
`deniedMcpServers` in the user's settings, because that works while Claude Code runs, so the command
runs from inside it, and it covers projects opened later. A connector goes by several names there (`claude.ai
Gmail` in the terminal, an id in the desktop app), so every name in the logs is written. A JSON file
that has comments is not rewritten; that server gets the step to do by hand. Claude Code plugin
servers and Cursor get the step by hand. The doctor no longer flags servers already turned off by
the agent's own switch, and its unused-server fixes name `saver mcp-off`.

## Consequences

- **Good:** the doctor's finding becomes one reversible command, in seven agents.
- **Bad or risky:** a change applies from the next session. A server denied in Claude
  Code disappears from `/mcp`, with no sign there of why; the output says so and names `mcp-on`. The
  desktop app hands connectors to its own sessions another way, and Claude Code's docs do not say the
  deny list covers them, so they may still load there. If an agent changes its
  file layout, the switch for it can write a key the agent ignores; the dry run shows the file and
  key first.
- **Follow-ups:** Claude Code plugin servers (`plugin:<plugin>:<server>`); the MCP tool spelling in
  Antigravity transcripts, which for now counts any mention of a server as a call.

## Impact on other repositories

None.

## Links

Card h11 on the TokenOps board; ADR 0027 (unused MCP servers); ADR 0013 (shared core).
