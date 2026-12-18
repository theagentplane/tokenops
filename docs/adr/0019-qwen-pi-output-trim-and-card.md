# 0019. Add Qwen Code and Pi, trim output wherever hooks can replace it, and end the doctor with a card

| Field | Value |
|---|---|
| Status | Proposed |
| Date | 2026-12-18 |
| Deciders | Susheem Koul |

## Context

Six coding agents have a TokenOps plugin on one shared core and governor (ADR 0017, 0018). Checked
against the installed versions on 2026-12-18:

- **Qwen Code** (0.30.6) is a Gemini CLI fork with its own chat records and Claude Code's hook
  names. Its hooks can hold a prompt, rewrite a command, replace a result
  (`updatedToolOutput.llmContent`), add context and stop a turn.
- **Pi** logs every call's usage in session files and loads JavaScript extensions, which can add a
  command and show text the model never reads.
- **Claude Code** (2.1.351) and **Codex** (0.178.0) can now replace a tool's output:
  `updatedToolOutput` and a `PostToolUse` block with a reason. The plugins only added a note
  (Claude Code) or did nothing (Codex).
- Claude Code and Qwen Code cut shell output themselves at about 30,000 and 25,000 characters, just
  under the 8,000-token default of `tool_output_cap`, so there the trim seldom acts on shell output.

## Options considered

### Option A: extend the shared core, thin adapters per agent

- Good: one trim, one cap, one card; an agent gets each where its hooks allow.
- Bad: every core change is copied into eight plugins, and each hook contract can change.

### Option B: one plugin per request, only where asked

- Good: smaller changes.
- Bad: the same feature would behave differently per agent.

## Decision

We will take Option A.

- Qwen Code gets the doctor and the full saver; Pi gets the doctor only.
- The trim runs on Claude Code (shell and MCP text results), Codex, Gemini CLI, Qwen Code, opencode
  and Copilot CLI. Claude Code's `Read` is left whole, because the tail of a trimmed file would
  carry wrong line numbers. Antigravity's hooks see no output, so it has none.
- `saver trim <tokens>` sets the size, 2,500 at least, since a trimmed result keeps about 2,000.
- The spend cap stays opt-in, on every agent whose hooks can hold a prompt: all but Copilot CLI and
  Pi.
- The doctor's last lines are a summary to share, and `doctor --card` writes it as an SVG. It is
  built only from totals and fixed wording. "Saved" counts only tokens trimmed from results, once,
  at the input price.

## Consequences

- **Good:** eight agents share one doctor; the saving we claim is one we measured.
- **Bad or risky:** the saving is a floor, so it reads low for people who mostly gain from RTK or
  the resume guard. A trim can hide a line the agent needed; the note tells it how to read the rest,
  which costs a call. Qwen Code and Pi install from a clone, since neither installs a subfolder of
  a repository.
- **Follow-ups:** a saver for Pi; installs that need no clone.

## Impact on other repositories

None.

## Links

ADR 0013, ADR 0017, ADR 0018; `tests/agent_live`, which runs the savers in the real agents.
