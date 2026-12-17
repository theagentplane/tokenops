# 0016. Ship TokenOps for Antigravity CLI as a plugin whose commands are answered by a hook

| Field | Value |
|---|---|
| Status | Proposed |
| Date | 2026-12-17 |
| Deciders | Susheem Koul, Tisha Chawla |

## Context

Antigravity CLI (`agy`) writes each conversation to
`~/.gemini/antigravity-cli/brain/<id>/.system_generated/logs/transcript_full.jsonl`; each
`PLANNER_RESPONSE` step carries the model, uncached input, cached input and output tokens. agy
plugins (`plugin.json`) ship skills, MCP servers, rules and hooks (`hooks.json`), but no slash
commands; agy names a plugin's skill `<plugin>:<skill>`, so a skill `doctor` in the plugin `tokenops`
is typed as `/tokenops:doctor`, the same command as in Claude Code and Gemini CLI. Hooks get camelCase JSON
on stdin (`conversationId`, `transcriptPath`, `lastUserInput`, `toolCall`), run in the plugin
folder, and must print a JSON object that agy parses strictly. A `PreInvocation` hook runs before
each model call and can show text (an injected `userMessage`; agy 1.6's terminal screen does not render
`systemMessage.metadata.user_markdown`, and an `errorMessage` shows as a red error) and end the turn (`terminationBehavior: "terminate"`). A `PreToolUse` hook can merge `overwrite`
into a tool's arguments. The contract is documented inside the agy 1.5.32 binary, and the payloads
were checked on a live install.

## Options considered

### Option A: skills for the commands, answered by the `PreInvocation` hook

`/tokenops:doctor 3` reaches the hook as `lastUserInput`; the hook runs the CLI, shows the report
to the user and ends the turn. The skill bodies only say what to do if the hooks did not run.

- Good: no model call; the same hooks carry saver mode (`PreInvocation` for the resume guard,
  `PreToolUse` and `PostToolUse` on `run_command` for smart RTK).
- Bad: relies on an agy-specific hook contract that may change between versions.

### Option B: skills whose body tells the model to run the CLI

- Bad: a model call per report, a command-permission prompt, and the skill cannot name the
  plugin's install folder.

## Decision

We will ship Option A. Hooks start Python as `python3 … || python …`. The RTK rewrite sends no
`decision`, so agy still asks for permission as it would for the original command.

## Consequences

- **Good:** Antigravity users get the doctor and saver mode from one plugin, and the doctor costs
  no quota.
- **Bad or risky:** agy does not pass a command's output to hooks, so a failing test is detected
  from the hook's `error` field only. The cache lifetime is not in the transcripts; a break is
  uncached input after 5 minutes idle. Subagent conversations are not told apart yet.
- **Follow-ups:** submit to the partner marketplace once the hook contract is public.

## Impact on other repositories

None.

## Links

ADR 0013 (shared core), ADR 0015 (Gemini CLI). Antigravity docs: plugins, build plugins.
