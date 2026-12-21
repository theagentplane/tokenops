# 0018. Ship TokenOps for opencode as a JS plugin and for Copilot CLI as a skills-and-hooks plugin

| Field | Value |
|---|---|
| Status | Proposed |
| Date | 2026-12-18 |
| Deciders | Susheem Koul |

## Context

opencode and GitHub Copilot CLI are two more coding agents with a plugin system, so the doctor
and saver mode can reach them the way they reach Claude Code, Codex, Gemini CLI and Antigravity
(ADR 0013, 0016, 0017).

- **opencode** (checked on 1.19.6) keeps every session in SQLite,
  `~/.local/share/opencode/opencode.db`; each assistant message carries
  `tokens {input, output, reasoning, cache {read, write}}`, with `input` excluding cached tokens.
  Plugins are JavaScript modules. Their hooks can register slash commands (`config`), run before a
  command (`command.execute.before`), rewrite a user message (`chat.message`), change a tool's
  arguments (`tool.execute.before`) and its output (`tool.execute.after`). `client.session.abort`
  stops the model call only when called from `experimental.chat.messages.transform`; a hook that
  throws shows "Unexpected server error". On Windows its shell tool runs PowerShell.
- **Copilot CLI** (checked on 1.0.128) writes `~/.copilot/session-state/<id>/events.jsonl`; each
  `session.usage_record` has `inputTokens` (cached included), `cacheReadTokens`,
  `cacheWriteTokens` and `outputTokens`. Plugins ship skills and command hooks (since 2.13.1 in the Agent Plugins v1.0.0 layout:
  `skills/` and `com.github.copilot/hooks/hooks.json`, found by location).
  `preToolUse` can replace a tool's arguments (`modifiedArgs`) and a non-zero exit denies the
  tool; `postToolUse` can replace the result (`modifiedResult`) or add context. The output of a
  `userPromptSubmitted` command hook is ignored, so a prompt cannot be held. Skills cannot expand
  `${PLUGIN_ROOT}`. Copilot bills AI credits, not tokens at list prices.

## Options considered

### Option A: a plugin per agent on the shared core and governor

opencode: an npm-shaped folder whose `index.js` registers `/tokenops-doctor`, `/tokenops-saver`
and `/tokenops-prices`, answers them from Python with no model call, and maps the governor's
`Decision` onto opencode's hooks (all five capabilities). Copilot CLI: three skills whose body
runs the CLI once, and hooks for `sessionStart`, `preToolUse` and `postToolUse` (context, command
and output capabilities only).

- Good: one engine; each agent gets what its hooks allow; nothing to `pip install`.
- Bad: relies on agent-specific hook contracts that may change between versions.

### Option B: doctor only, from the outside (`uvx tokenops doctor --agent ...`)

- Good: no plugin to maintain.
- Bad: no saver mode, and users have to leave the agent to see the report.

## Decision

We will ship Option A, both on the governor of ADR 0017. Copilot CLI gets no resume guard and no
spend cap until its hooks can hold a prompt; its doctor report is one short model turn, since a
skill is the only way to add a command. Models TokenOps has no price for (opencode's free models,
for one) are priced as Claude Sonnet 5.5, and Copilot's report says its dollars are list prices,
not AI credits.

## Consequences

- **Good:** six agents share one doctor and one saver; on Windows both run from plain PowerShell
  (`py -3` for opencode, `bin\tokenops.cmd` for Copilot, which skips the Store Python alias).
- **Bad or risky:** opencode's abort works only from an experimental hook; Copilot's
  `preToolUse` fails closed, so its hook always exits 0.
- **Follow-ups:** publish `tokenops-opencode` to npm so the install is
  `opencode plugin tokenops-opencode -g`; the doctor footer suggests the resume guard on Copilot,
  where it cannot run.

## Impact on other repositories

None.

## Links

ADR 0013, ADR 0016, ADR 0017; `integrations/opencode/README.md`, `integrations/copilot-cli/README.md`.
