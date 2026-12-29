# 0014. Ship TokenOps for Codex as skills and hooks, installed from this repository's marketplace

| Field | Value |
|---|---|
| Status | Proposed |
| Date | 2026-12-17 |
| Deciders | Susheem Koul, Tisha Chawla |

## Context

Codex CLI writes every session to `~/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl`, with one
`token_usage_record` per model response (input including cached tokens, cached input, cache
writes, output including reasoning). Codex plugins (`.codex-plugin/plugin.json`) ship skills, MCP
servers and hooks (`hooks/hooks.json`); they do not ship slash commands. Plugin hooks run only
after the user trusts them in `/hooks`, and plugins with hooks are not eligible for the public
plugin directory. A repository can publish a marketplace at `.agents/plugins/marketplace.json`.
OpenAI's prompt cache is automatic, with no write premium in Codex's logs, and keeps an idle
prefix for minutes, not an hour.

## Options considered

### Option A: a Codex plugin from the shared core, skills for the commands

`integrations/codex/` holds the manifest, three skills (`$tokenops:doctor`, `$tokenops:saver`,
`$tokenops:prices`) that run the bundled CLI, four hooks (session start, prompt submit, shell
before and after) and a rollout reader. Installed with `codex plugin marketplace add
theagentplane/tokenops`.

- Good: the same report, guard and RTK rules as Claude Code; one install for doctor and saver.
- Bad: `$tokenops:doctor` instead of `/tokenops:doctor`; users trust the hooks once.

### Option B: doctor only, listed in the public directory

- Good: discoverable in Codex's directory.
- Bad: no saver mode. Can be added later as a second, hook-free listing.

## Decision

We will ship Option A. The Codex surface prices a break as uncached input after more than 10
minutes idle, and suggests `/compact` or `/new`.

Updated 2026-12-29: the doctor uses OpenAI's lifetime for the model (30 minutes for GPT-5.6 and later)
and counts a break only when the log shows the uncached input. The resume guard cannot see that before
the message is sent, so on a ChatGPT plan it waits 2 hours, says the cache has "probably" expired, and
suggests `/new` first, because `/compact` would read the conversation uncached too.

## Consequences

- **Good:** Codex users get the doctor and saver mode with two commands.
- **Bad or risky:** the hook payload's tool name for shell commands is not fixed by the docs, so the
  hooks match `Bash`, `shell`, `exec_command`, `local_shell` and `unified_exec`; the 10-minute cache
  lifetime is OpenAI's stated typical range, not read from the logs. On Windows, Codex's sandbox
  cannot start the Store `python` alias, so the skill asks to run outside the sandbox.
- **Follow-ups:** a hook-free listing in the public directory; confirm the shell tool name on a
  live session with trusted hooks.

## Impact on other repositories

None.

## Links

ADR 0013 (shared core). Codex docs: build plugins, hooks.
