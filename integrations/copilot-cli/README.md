# TokenOps for GitHub Copilot CLI

**Why am I hitting my Copilot limit?** One skill names the prompts that cost you the most, says
why, and what to change. Read from your own Copilot CLI session logs, on your machine. Same
engine as [TokenOps for Claude Code](../claude-code/README.md).

```
/tokenops-doctor

  Why am I hitting my limit?   (last 30 days, 5 sessions, 5 prompts, $0.19 at API list prices)

  Your 3 most expensive prompts  (78% of usage)

  #1  Fri 01:37  shop-api  "Run the tests and fix the failing one..."
      ███████░░░░░░░░░░░░░ 33% of that day  |  2x your typical prompt
      BIG NEW INPUT  24k new tokens entered the context
  ...
```

## Install

```
copilot plugin marketplace add theagentplane/tokenops
copilot plugin install tokenops@tokenops
```

Run these in a terminal (PowerShell is fine), then restart Copilot CLI. To update,
`copilot plugin update tokenops`. Then, in Copilot CLI:

| Skill | What it does |
|---|---|
| `/tokenops-doctor [days]` | Where your usage goes and what to change (last 7 days by default) |
| `/tokenops-doctor --card` | Also write a small picture of the summary, to share |
| `/tokenops-saver on\|off\|status` | Saver mode (below) |
| `/tokenops-prices status\|refresh\|auto on\|auto off` | How old the prices are; refresh them |

Copilot CLI plugins ship skills, not commands, so the model runs the report with one shell
command and shows it (one short model turn). The first time, Copilot asks to allow running a
file in the plugin's folder: allow it. Needs Python 3.9+; nothing to `pip install`. On Windows
the skills and hooks start Python through `bin\tokenops.cmd`, which finds a real `python.exe`
and skips the Microsoft Store alias. From a terminal, `python scripts/tokenops_cli.py doctor` in
this folder runs the same report.

## Saver mode

`/tokenops-saver on` turns on the hooks' saver features. Off by default; every hook fails open
(a `preToolUse` hook always exits 0, since a failing one would deny the tool).

- **Smart RTK.** With [RTK](https://github.com/rtk-ai/rtk) installed, shell commands are rewritten
  to their compact RTK form, except file reads, diffs and the test run after a failing one. In
  PowerShell only plain calls of programs such as `git` or `npm` are rewritten, never cmdlets.
  The rewrite only changes the command: your own permission rules still decide whether it runs.
- **Tool policies** (the same ones the TokenOps SDK runs): a tool result over about 8,000 tokens
  is trimmed to its start and end with a note on how to read the rest (`/tokenops-saver trim 4000`
  sets the size, 2,500 or more), and an agent that repeats
  a call that keeps returning the same thing is told so.
- **Measured, not guessed.** Smart RTK is on in a random half of your sessions; after 10 on and 10
  off the saver keeps it only if it saves.
- Copilot CLI ignores what a command hook answers to `userPromptSubmitted`, so it cannot hold a
  prompt: the resume guard and the spend cap do not run here.

## How it reads your usage

Copilot CLI writes each session to `~/.copilot/session-state/<session id>/events.jsonl`
(`$COPILOT_HOME` if set). Each `session.usage_record` event is one model call with `model`,
`inputTokens` (cached included), `cacheReadTokens`, `cacheWriteTokens` and `outputTokens`
(reasoning included). Typed prompts are the `user.message` events. Calls made by a subagent
count toward cost but not as your prompts.

Copilot bills AI credits, not dollars. TokenOps prices each call at the API list price of the
model it used (Claude, GPT and Gemini models are in its price book; others are priced as Claude
Sonnet 5.5), so read the dollars as where your usage goes.

## What it runs, reads and stores

- **Runs:** Python with the scripts in this folder, standard library only; and `rtk rewrite`
  when saver mode is on and RTK is installed.
- **Reads:** your Copilot CLI session logs, and `~/.copilot` (installed plugins, hooks,
  settings) to see whether RTK or caveman is already set up.
- **Stores:** saver settings and per-session A/B choices in `~/.tokenops/copilot-cli`
  (`$TOKENOPS_DATA` if set).
- **Sends:** nothing, except a price refresh you ask for (one GET of LiteLLM's public price file).

## Development

`copilot --plugin-dir integrations/copilot-cli` runs Copilot CLI with this folder as a plugin.
The `tokenops_core` and `tokenops_engine` folders here are generated: edit `integrations/core` or
`src/tokenops/framework`, then run `python scripts/sync-agent-plugins.py`. Tests:
`python -m pytest tests/copilot_cli`.
