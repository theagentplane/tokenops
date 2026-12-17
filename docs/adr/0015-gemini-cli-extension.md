# 0015. Ship TokenOps for Gemini CLI as an extension whose commands are answered by a hook

| Field | Value |
|---|---|
| Status | Proposed |
| Date | 2026-12-17 |
| Deciders | Susheem Koul, Tisha Chawla |

## Context

Gemini CLI writes each session to `~/.gemini/tmp/<project>/chats/session-*.jsonl`, with `tokens`
{input including cached, cached, output, thoughts} on every model response. Extensions
(`gemini-extension.json`) ship custom commands (`commands/<group>/<name>.toml`, invoked as
`/<group>:<name>`) and hooks (`hooks/hooks.json`). Command files cannot refer to the extension's
folder: `${extensionPath}` is substituted only in `gemini-extension.json` and `hooks/hooks.json`,
and a command's `!{...}` shell step asks for confirmation each time and is refused in headless
mode. A `BeforeAgent` hook sees the prompt after the command is expanded and can deny the turn
with a reason, which Gemini CLI shows to the user without calling the model.

## Options considered

### Option A: commands that expand to a marker the `BeforeAgent` hook answers

`/tokenops:doctor 3` expands to `TokenOps command: doctor 3`; the hook runs the CLI and denies the
turn with the report as the reason. If the hooks are off, the model receives the marker with a
short note asking it to tell the user to enable them.

- Good: no model call, no shell confirmation, works headless; the hooks needed for saver mode are
  the same ones.
- Bad: depends on hooks being enabled; the report shows under Gemini CLI's "blocked" label.

### Option B: commands with a `!{...}` shell step

- Bad: no way to name the extension's script from a command file; a confirmation on every run.

### Option C: an MCP server with doctor, saver and prices tools

- Good: also callable by the model when asked "why am I hitting my limit?".
- Bad: a model call per report, and the report is paid for twice (tool result, then repeated).

## Decision

We will ship Option A. Saver mode uses the same hooks: `BeforeAgent` for the resume guard,
`BeforeTool` and `AfterTool` on `run_shell_command` for smart RTK. Hooks start through a small
Node launcher (`bin/run.js`), since Node is always there with Gemini CLI and Python may be `py`.

## Consequences

- **Good:** Gemini CLI users get the doctor and saver mode from one extension, and the doctor costs
  no quota.
- **Bad or risky:** the Gemini cache lifetime is not in the logs; a break is uncached input after
  5 minutes idle, Gemini's documented default for implicit caching. The doctor needs Python 3.9+.
- **Follow-ups:** an MCP tool if users ask the model for the report in their own words.

## Impact on other repositories

None.

## Links

ADR 0013 (shared core). Gemini CLI docs: extensions reference, custom commands, hooks reference.
